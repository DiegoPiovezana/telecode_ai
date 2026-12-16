"""Migração Windows com perfil temporário e Telegram simulado."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from core import windows_import as m
from core.desktop_outbox import Outbox
from core.telegram_settings import _save
from core.usage_profiles import write_catalog, catalog_path
from core.account_manager import _protect


@unittest.skipUnless(os.name == "nt", "DPAPI do Windows")
class Migration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()

        def cleanup():
            # O Windows pode adiar a remoção de uma entrada recém-renomeada.
            for attempt in range(6):
                try:
                    directory.cleanup()
                    return
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 145 or attempt == 5:
                        raise
                    time.sleep(0.1 * (attempt + 1))

        self.addCleanup(cleanup)
        base = Path(directory.name).resolve()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(base)))
        self.root = base / "origem ã"
        self.source = self.root / "data"
        self.dest = base / "Windows" / "data"
        self.project = base / "Projeto ç"
        for path in [self.source, self.dest, self.project]:
            path.mkdir(parents=True)
        self.token = "123456:" + "x"*32
        self.enterContext(patch.object(m.Config, "TELEGRAM_BOT_TOKEN", self.token))
        (self.root / ".env").write_text("BOT_CODEX_BIN=unsafe\nTELEGRAM_BOT_TOKEN=" + self.token)
        (self.root / "run.py").write_text("raise AssertionError")
        self.active = self.source / "access_key.json"
        self.target = self.dest / "access_key.json"
        self.final = self.dest.parent / "profile.bin"
        gate = m.AccessGate(self.active)
        gate.pair(42, desktop_identity="test")
        self.scope = m.scope_for(gate, 42)
        self.entries = {"a"*64: {"profile": "c"*32, "projects": [m.project_key(self.project)]}}
        write_catalog(gate, 42, self.scope, self.entries)
        self.values = dict(pin=92, names={"a"*64: "Test"}, allow_copy=True, alerts=False,
                           auto_switch=[m.project_key(self.project)], forum={"topics": {"2": {"pin": 19}}},
                           selection=dict(account="a"*64, session="b"*64, tree="d"*64, thread_id="original"))
        _save(gate, 42, self.scope, self.values)
        self.req = dict(source=str(self.root), project=str(self.project), scope=self.scope, input=True)
        self.bot = AsyncMock()
        self.bot.username = "demo_bot"
        self.bot.get_webhook_info.return_value.url = ""
        self.bot.__aenter__.return_value = self.bot
        self.confirm = Mock(return_value=True)
        self.acquire = Mock(return_value=True)
        self.release = Mock()

    async def move(self):
        return await m.migrate(self.req, lambda token: self.bot, self.confirm, self.acquire, self.release, self.dest)

    async def test_preserves_scope_topics_grants_and_original_selection(self):
        self.assertEqual(await self.move(), "IMPORTED")
        self.assertFalse(self.active.exists())
        self.assertFalse(m.AccessGate(self.active.with_suffix(".json.migrating")).paired_user_id())
        gate = m.AccessGate(self.target)
        self.assertEqual(m.scope_for(gate, 42), self.scope)
        self.assertEqual(m.preferences(gate, 42, self.scope), self.values)
        self.assertEqual(m.read_catalog(gate, 42, self.scope), self.entries)
        self.assertNotIn(self.token.encode(), self.final.read_bytes())
        saved = json.loads(_protect(self.final.read_bytes(), True))
        self.assertEqual(saved["Token"], self.token)
        self.assertEqual(saved["Project"], str(self.project))
        self.assertTrue(saved["Input"])
        self.assertFalse(saved["Hooks"])
        self.assertEqual(await self.move(), "OCCUPIED")
        self.bot.get_updates.assert_not_called()
        self.release.assert_called_once()

    async def test_cleanup_checks_installed_pair_and_preserves_bytes(self):
        env = self.root / ".env"
        rest = "# opção\r\nOUTRA=ç\n".encode()
        env.write_bytes(rest + env.read_bytes())
        self.assertEqual(await self.move(), "IMPORTED")
        original = env.read_bytes()
        self.assertEqual(m.clean_legacy(self.root, self.dest), "VERIFIED")
        self.assertEqual(env.read_bytes(), original)
        self.assertEqual(m.clean_legacy(self.root, self.dest, apply=True), "CLEANED")
        self.assertEqual(env.read_bytes(), original.split(b"TELEGRAM_BOT_TOKEN=")[0])
        self.assertFalse(list(self.root.glob(".telecode-*.tmp")))
        self.assertTrue(m.AccessGate(self.target).paired_user_id())

    async def test_cleanup_refuses_divergence_and_ambiguous_source(self):
        self.assertEqual(await self.move(), "IMPORTED")
        env = self.root / ".env"
        original = env.read_bytes()
        for raw in [original+b"x", original+b"\n"+original, original+b"\nOTHER="+self.token.encode()]:
            env.write_bytes(raw)
            with self.assertRaises(ValueError):
                m.clean_legacy(self.root, self.dest, apply=True)
            self.assertEqual(env.read_bytes(), raw)
        env.write_bytes(original)
        self.active.write_text("{}")
        with self.assertRaises(ValueError):
            m.clean_legacy(self.root, self.dest, apply=True)
        self.active.unlink()
        from core.desktop_rpc import DesktopError
        m.AccessGate(self.target).unpair()
        with self.assertRaises(DesktopError):
            m.clean_legacy(self.root, self.dest, apply=True)
        self.assertEqual(env.read_bytes(), original)

    async def test_blocked_live_bot_pending_webhook_and_cancel(self):
        self.acquire.return_value = False
        self.assertEqual(await self.move(), "DUPLICATE")
        self.acquire.return_value = True
        out = Outbox(self.source / "desktop-queue.sqlite")
        receipt = out.reserve("old", "owner")
        self.assertEqual(await self.move(), "BUSY")
        out.finish(receipt)
        self.bot.get_webhook_info.return_value.url = "blocked"
        self.assertEqual(await self.move(), "WEBHOOK")
        self.confirm.assert_not_called()
        self.bot.get_webhook_info.return_value.url = ""
        self.confirm.return_value = False
        self.assertEqual(await self.move(), "CANCEL")
        self.assertTrue(self.active.exists())
        self.assertFalse(self.target.exists())

    async def test_corruption_and_project_substitution(self):
        self.req["project"] = str(self.root)
        with self.assertRaises(ValueError):
            await self.move()
        self.req["project"] = str(self.project)
        self.req["scope"] = "invalid"
        with self.assertRaises(ValueError):
            await self.move()
        self.req["scope"] = self.scope
        catalog_path(self.scope).write_text("{}")
        from core.desktop_rpc import DesktopError
        with self.assertRaises(DesktopError):
            await self.move()
        self.confirm.assert_not_called()

    async def test_failure_restores_source_and_retry_after_interrupted_move(self):
        before = self.active.read_bytes()
        rename = Path.rename

        def fail(path, target):
            if target == self.final:
                raise OSError()
            return rename(path, target)

        with patch.object(Path, "rename", fail), self.assertRaises(OSError):
            await self.move()
        self.assertEqual(self.active.read_bytes(), before)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.final.exists())
        self.active.rename(self.active.with_suffix(".json.migrating"))
        self.target.write_bytes(before)
        self.assertEqual(await self.move(), "IMPORTED")

    async def test_changes_during_confirmation_and_existing_destination(self):
        def changed(message):
            self.active.write_text("{}")
            return True
        self.confirm.side_effect = changed
        self.assertEqual(await self.move(), "CHANGED")
        self.target.write_bytes(b"untouched")
        self.assertEqual(await self.move(), "OCCUPIED")
        self.assertEqual(self.target.read_bytes(), b"untouched")
        self.assertFalse(self.final.exists())
