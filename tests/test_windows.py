"""Primeira configuração, isolamento e parada da bandeja sem contato com o Telegram."""

import asyncio
import json
import os
from contextlib import nullcontext
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.ext import ApplicationHandlerStop
from windows import bridge


class WindowsApp(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    @staticmethod
    def update(uid=5, text="/start local", private=True, forwarded=False, bot=False):
        return NS(message=NS(text=text, sender_chat=None, via_bot=None, forward_origin=forwarded),
                  update_id=1, effective_user=NS(id=uid, is_bot=bot),
                  effective_chat=NS(type="private" if private else "supergroup", id=uid if private else -1))

    async def test_link_matches_only_original_private_sender(self):
        client = NS(get_updates=AsyncMock(return_value=[
            self.update(1, private=False), self.update(2, forwarded=True), self.update(3, bot=True),
            self.update(4, text="/start antigo"), self.update(5)]))
        self.assertEqual(await bridge.claimant(client, "local", time.monotonic() + 1), 5)
        self.assertIsNone(await bridge.claimant(client, "local", time.monotonic() - 1))
        client.get_updates.assert_awaited_once()

    async def test_no_takeover_or_webhook_replacement(self):
        client = AsyncMock()
        client.username = "bot_teste"
        client.get_webhook_info.return_value = NS(url="https://example.invalid")
        gate = MagicMock()
        gate.paired_user_id.return_value = 88
        with patch.object(bridge, "Bot") as bot, patch.object(bridge, "AccessGate", return_value=gate), \
             patch.object(bridge, "emit") as emit:
            bot.return_value.__aenter__.return_value = client
            await bridge.setup({"action": "pair"})
            emit.assert_called_with("WEBHOOK")
            client.get_webhook_info.return_value = NS(url="")
            await bridge.setup({"action": "pair"})
            emit.assert_called_with("PAIRED")
            gate.pair.assert_not_called()
            client.get_updates.assert_not_called()
            client.delete_webhook.assert_not_called()

    async def test_pair_cancel_and_changed_identity(self):
        client = AsyncMock()
        client.username = "bot_teste"
        client.get_webhook_info.return_value = NS(url="")
        gate = MagicMock()
        gate.paired_user_id.return_value = None
        gate.path.exists.return_value = False
        gate.path.is_file.return_value = False
        account = NS(label="a***@example.invalid", workspace_type="personal")
        with patch.object(bridge, "Bot") as bot, patch.object(bridge, "AccessGate", return_value=gate), \
             patch.object(bridge, "emit") as emit, patch.object(bridge, "connect"), \
             patch.object(bridge, "login", AsyncMock(side_effect=[account, account, NS(label="other")])), \
             patch.object(bridge, "claimant", AsyncMock(return_value=42)), patch.object(bridge.sys, "stdin") as stdin:
            bot.return_value.__aenter__.return_value = client
            stdin.buffer.readline.side_effect = [b"NO", b"YES"]
            await bridge.setup({"action": "pair"})
            emit.assert_called_with("CANCEL")
            await bridge.setup({"action": "pair"})
            emit.assert_called_with("CODEX")
            gate.pair.assert_not_called()

    async def test_stop_is_serialized_and_defers_busy_outbox_and_registration(self):
        desk = NS(running=None, outbox=NS(busy=MagicMock(return_value=True)), _lock=asyncio.Lock())
        app = NS(bot_data={"desktop": desk}, add_handler=MagicMock(), stop_running=MagicMock(), running=False)
        bridge.supervise(app)
        handler = app.add_handler.call_args.args[0]
        app.bot_data["tray"].cancel()
        await asyncio.gather(app.bot_data["tray"], return_exceptions=True)
        with patch.object(bridge, "registration_lock", return_value=nullcontext()) as lock, \
                patch.object(bridge, "emit") as emit:
            async def stop():
                with self.assertRaises(ApplicationHandlerStop):
                    await handler.callback(bridge.Stop(), None)
            await handler.callback(self.update(), None)
            await stop()
            emit.assert_called_with("BUSY")
            desk.outbox.busy.return_value = False
            desk.running = object()
            await stop()
            desk.running = None
            app.bot_data["reply_tasks"] = [asyncio.get_running_loop().create_future()]
            await stop()
            app.bot_data["reply_tasks"].clear()
            lock.side_effect = RuntimeError("em cadastro")
            await stop()
            app.stop_running.assert_not_called()
            lock.side_effect = None
            await stop()
            app.stop_running.assert_called_once()
            with self.assertRaises(ApplicationHandlerStop):
                await handler.callback(self.update(), None)

    def test_hook_owns_only_exact_definition_and_never_overwrites_existing(self):
        home = self.root / "user"
        config = home / ".codex/hooks.json"
        config.parent.mkdir(parents=True)
        db = self.root / "hooks/events.sqlite"
        fake = self.root / "bridge.py"
        fake.with_name("desktop_alert_hook.py").write_text("# teste")
        with patch.object(bridge, "__file__", str(fake)), patch.object(Path, "home", return_value=home), \
                patch.object(bridge, "signal_path", return_value=db):
            config.write_text('{"hooks": {}}')
            self.assertEqual(bridge.hooks(self.root), "EXISTING")
            self.assertEqual(bridge.hooks(self.root, True), "EXISTING")
            self.assertEqual(config.read_text(), '{"hooks": {}}')
            config.unlink()
            self.assertEqual(bridge.hooks(self.root), "HOOKS")
            self.assertTrue(db.exists())
            self.assertEqual(set(json.loads(config.read_text())["hooks"]), {"PermissionRequest", "PreToolUse"})
            self.assertEqual(bridge.hooks(self.root, True), "REMOVED")
            self.assertFalse(config.exists())
        with self.assertRaises(ValueError):
            bridge.hook_document(Path("python.exe"), Path("local%APPDATA%/file.py"), "project")

    def test_installed_build_never_reads_checkout_token(self):
        import subprocess
        import sys
        env = dict(os.environ, TELEGRAM_BOT_TOKEN="123456:TEST", TELECODEAI_INSTALLED="1",
                   LOCALAPPDATA=str(self.root))
        result = subprocess.run([sys.executable, "-B", "-c",
            "from config import Config,DATA_DIR; assert not Config.TELEGRAM_BOT_TOKEN; print(DATA_DIR.name)"],
            capture_output=True, env=env, check=True)
        self.assertEqual(result.stdout.strip(), b"data")
        self.assertTrue((self.root / "TeleCodeAI/Windows/data").is_dir())

    @unittest.skipUnless(os.name == "nt", "mutex nativo do Windows")
    def test_one_process_per_bot_and_per_installation(self):
        import run
        import secrets
        token = secrets.token_hex(32)
        mock_path = self.root / "fake.py"
        fake = self.root / "other.py"
        with patch.object(run, "__file__", str(mock_path)), patch.object(run.Config, "TELEGRAM_BOT_TOKEN", token):
            self.assertTrue(run.acquire_single_instance())
            with patch.object(run, "_instance_handles", []):
                with patch.object(run, "__file__", str(fake)):
                    self.assertFalse(run.acquire_single_instance())
                    self.assertFalse(run._instance_handles)
                with patch.object(run.Config, "TELEGRAM_BOT_TOKEN", token + "2"):
                    self.assertFalse(run.acquire_single_instance())
                    self.assertFalse(run._instance_handles)
            run.release_single_instance()
            self.assertTrue(run.acquire_single_instance())
            run.release_single_instance()
