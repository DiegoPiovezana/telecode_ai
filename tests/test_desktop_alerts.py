"""Índices, contas e Telegram simulados. Nenhum login ou mensagem real."""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
import unittest
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import test_desktop_menu as menu
from bot.desktop_alerts import Alerts, stop_alerts
from core.alert_signals import initialize, read_signals
from core.conversation_routes import project_key
from core.desktop_alerts import Activity, activity, live_status
from core.desktop_profiles import login
from core.desktop_rpc import DesktopError
from core.telegram_settings import alerts_enabled, set_alerts


class AlertTests(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    keys = staticmethod(menu.TelegramMenu.keys)
    click = menu.TelegramMenu.click

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.monitor = Alerts(self.ctx.application)
        self.data["alerts"] = self.monitor
        self.tid = str(uuid4())
        self.b.thread["id"] = self.tid
        self.item = Activity(self.tid, "turn", "inProgress", "Título", self.accounts[1].tag)
        self.rows = {self.tid: self.item}
        self.index = self.enterContext(patch("bot.desktop_alerts.activity", return_value=self.rows))
        self.live = self.enterContext(patch("bot.desktop_alerts.live_status", return_value={}))
        self.addAsyncCleanup(stop_alerts, self.ctx.application)

    async def tick(self):
        self.monitor.next_live = 0
        await self.monitor.conversations(42, self.scope)
        await self.monitor.deliver(42, self.scope)

    async def test_inactive_account_completion_and_signed_read_only_button(self):
        await self.prepare(0)
        self.ctx.user_data["selected"] = "other"
        selected = self.service.route
        await self.tick()
        self.bot.send_message.assert_not_called()
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        self.assertTrue(sent["protect_content"])
        self.assertEqual(sent["chat_id"], 42)
        self.assertIn("Turno concluído", sent["text"])
        self.assertNotIn("Mensagem original", sent["text"])
        key = self.keys(self.bot.send_message.await_args)["💬 Abrir conversa"]
        self.assertLessEqual(len(key.encode()), 64)
        await self.click(key)
        self.assertIn("Mensagem original", self.message.reply_text.await_args.args[0])
        self.assertEqual(self.ctx.user_data["selected"], "other")
        self.assertEqual(self.service.route, selected)
        self.assertNotIn("target", self.ctx.user_data)
        self.b.start_turn.assert_not_called()
        self.b.resume.assert_not_called()
        with self.assertRaises(DesktopError):
            await self.click(key[:-2] + "zz")
        await self.service.permission(42, self.service.routes(42)[1], False)
        with self.assertRaises(DesktopError):
            await self.click(key)

    async def test_waiting_changes_and_legacy_visibility(self):
        self.rows[self.tid] = replace(self.item, tag=None)
        for event, label in [("question", "resposta"), ("approval", "Aprovação"), ("visible", "Falha")]:
            self.live.return_value = {self.tid: (self.item.tag, event)}
            if event == "visible":
                self.rows[self.tid] = replace(self.rows[self.tid], status="failed")
            await self.tick()
            await self.tick()
            self.assertIn(label, self.bot.send_message.await_args.kwargs["text"])
        self.assertEqual(self.bot.send_message.await_count, 3)

    async def test_no_backlog_ungranted_or_pending(self):
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.tick()
        self.service.outbox.reserve(self.tid, self.item.tag)
        self.rows[self.tid] = replace(self.item, status="failed")
        await self.tick()
        self.rows[self.tid] = replace(self.item, tag=self.accounts[0].tag)
        await self.tick()
        self.rows[self.tid] = replace(self.rows[self.tid], status="completed")
        await self.tick()
        self.bot.send_message.assert_not_called()

    async def test_limits_all_profiles_deduplicate_and_delay_errors(self):
        async def poll():
            await self.monitor.quotas(42, self.scope)
            await self.monitor.deliver(42, self.scope)
        await poll()
        self.a.data["rateLimitsByLimitId"]["codex"]["secondary"]["usedPercent"] = 100
        await poll()
        await poll()
        self.bot.send_message.assert_awaited_once()
        sent = self.bot.send_message.await_args.kwargs
        self.assertIn("5h esgotado", sent["text"])
        self.assertIn("Conta 1", sent["text"])
        self.assertNotIn("@", sent["text"])
        self.a.user = "other"
        await poll()
        self.bot.send_message.assert_awaited_once()
        await poll()
        self.assertIn("Falha", self.bot.send_message.await_args.kwargs["text"])
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await poll()
        self.assertIn("semanal", self.bot.send_message.await_args.kwargs["text"])

    async def test_default_on_can_disable_and_reenable(self):
        self.assertTrue(alerts_enabled(self.gate, 42, self.scope))
        page = await self.click("nav:privacy")
        page = await self.click(self.keys(page)["🔕 Desativar alertas"])
        self.assertFalse(alerts_enabled(self.gate, 42, self.scope))
        self.assertIsNone(self.monitor.bind())
        await self.click(self.keys(page)["🔔 Ativar alertas"])
        self.assertTrue(alerts_enabled(self.gate, 42, self.scope))
        self.assertIn("alert_task", self.data)

    async def test_disable_and_repair_cancel_queued_delivery(self):
        await self.tick()
        self.rows[self.tid] = replace(self.item, status="completed")
        await self.monitor.conversations(42, self.scope)
        self.assertTrue(self.monitor.pending)
        set_alerts(self.gate, 42, self.scope, False)
        await self.monitor.deliver(42, self.scope)
        self.gate.unpair()
        self.gate.pair(42, desktop_identity="owner")
        self.assertNotEqual(self.monitor.bind(), (42, self.scope))
        self.bot.send_message.assert_not_called()

    async def test_live_flags_require_authorized_proxy(self):
        self.gate.register_account(42, (await login(self.b)).fingerprint, "owner")
        call = self.b.call

        async def handle(method, params):
            if method == "thread/loaded/list":
                return {"data": [self.tid, str(uuid4())]}
            return await call(method, params)

        @asynccontextmanager
        async def proxy(*, allow_input):
            self.assertFalse(allow_input)
            yield self.b

        self.service.connector = proxy
        self.b.call = handle
        for flag, event in [("waitingOnApproval", "approval"), ("waitingOnUserInput", "question")]:
            self.b.thread["status"] = {"type": "active", "activeFlags": [flag]}
            statuses = await live_status(self.service, 42, {self.tid})
            self.assertEqual(statuses, {self.tid: (self.item.tag, event)})

    async def test_read_only_index_filters_and_latest(self):
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id, name, creator_user_id, creator_account_id, cwd, archived, "
                       "source, model_provider, attached_thread_parent_id, history_mode)")
            db.execute("CREATE TABLE thread_spawn_edges(child_thread_id)")
            db.execute("INSERT INTO threads VALUES (?, ?, 'usr', 'B', ?, 0, 'vscode','openai',NULL,'paginated')",
                       (self.tid, "exemplo@example.test", str(self.root)))
            db.commit()
        with closing(sqlite3.connect(self.root / "thread_history_1.sqlite")) as db:
            db.execute("CREATE TABLE thread_turns(thread_id, turn_id, status, rollout_ordinal, completed_at)")
            db.executemany("INSERT INTO thread_turns VALUES (?, ?, ?, ?, 123)",
                           [(self.tid, "a", "completed", 1), (self.tid, "b", "failed", 2)])
            db.commit()
        result = activity(self.service, 42, self.root)[self.tid]
        self.assertEqual(result.tag, self.item.tag)
        self.assertEqual(result.status, "failed")
        self.assertNotIn("@", result.name)
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.execute("UPDATE threads SET archived=1")
            db.commit()
        self.assertFalse(activity(self.service, 42, self.root))

    async def test_hook_is_passive_private_and_scoped(self):
        hook = self.root / "hook.py"
        hook.write_bytes(Path("scripts/desktop_alert_hook.py").read_bytes())
        database = self.root / "events.sqlite"
        initialize(database)
        self.enterContext(patch("core.alert_signals.signal_path", return_value=database))
        key = project_key(self.root)
        event = dict(hook_event_name="PermissionRequest", cwd=str(self.root), turn_id=self.item.turn,
                     tool_name="Bash", tool_input={"command": "private command never retained"})

        def fire(**changes):
            result = subprocess.run([sys.executable, "-I", "-B", "-S", str(hook), key],
                                    input=json.dumps(dict(event, **changes)).encode(),
                                    capture_output=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

        fire()
        self.assertFalse(read_signals(self.root))
        fire(cwd=str(self.root.parent))
        fire(hook_event_name="PreToolUse")
        self.assertFalse(read_signals(self.root))
        fire()
        self.assertNotIn(b"private command", database.read_bytes())
        self.live.side_effect = DesktopError("indisponível")
        await self.tick()
        await self.tick()
        self.bot.send_message.assert_awaited_once()
        self.assertIn("Aprovação", self.bot.send_message.await_args.kwargs["text"])
        fire(hook_event_name="PreToolUse", tool_name="request_user_input_async")
        await self.tick()
        self.assertIn("resposta", self.bot.send_message.await_args.kwargs["text"])
        await self.monitor.close_signals()
        fire()
        self.assertFalse(read_signals(self.root))
        self.b.start_turn.assert_not_called()
