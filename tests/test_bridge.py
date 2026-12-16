"""Unit tests for Telegram Codex Bridge modules."""

import os
import json
import time
import base64
import unittest
import tempfile
from unittest.mock import patch, AsyncMock, MagicMock
import config
from pathlib import Path
from config import Config
from core.account_manager import AccountManager
from core.project_manager import ProjectManager
from core.usage_tracker import UsageTracker
from bot.keyboards import (
    main_menu_keyboard,
    accounts_keyboard,
    projects_keyboard,
    approval_keyboard,
    threads_keyboard,
    path_hash
)

class TestConfigAndState(unittest.TestCase):
    def test_state_load_and_save(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, "STATE_FILE", Path(directory) / "state.json"):
            state = Config.load_state()
            self.assertIn("active_project_dir", state)
            with patch("core.access_key.AccessGate.paired_user_id", return_value=None):
                self.assertFalse(Config.is_user_allowed(42, "akewin"))
            with patch("core.access_key.AccessGate.paired_user_id", return_value=42):
                self.assertTrue(Config.is_user_allowed(42, "novo_nome"))
                self.assertTrue(Config.is_user_allowed(42, None))
                self.assertFalse(Config.is_user_allowed(43, "akewin"))

class TestAccountManager(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        with patch("core.account_manager.ACCOUNTS_FILE", Path(self.tempdir.name) / "accounts.json"), patch.object(Config, "CODEX_AUTH_FILE", Path(self.tempdir.name) / "auth.json"):
            self.manager = AccountManager()

    def test_jwt_decoder(self):
        # Create a mock JWT
        payload = {"email": "testuser@example.com", "name": "Test User", "exp": 1999999999}
        header = {"alg": "none", "typ": "JWT"}
        enc_h = base64.urlsafe_b64encode(json.dumps(header).encode()).decode().rstrip("=")
        enc_p = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        token = f"{enc_h}.{enc_p}."
        
        decoded = self.manager._decode_jwt(token)
        self.assertEqual(decoded.get("email"), "testuser@example.com")
        self.assertEqual(decoded.get("name"), "Test User")

    def test_account_switch_vault(self):
        # Test storing and switching accounts in vault
        vault = self.manager._load_vault()
        vault["accounts"]["acc1@example.com"] = {
            "email": "acc1@example.com",
            "name": "Account One",
            "auth_data": {"auth_mode": "chatgpt", "tokens": {"access_token": "test-access", "refresh_token": "test-refresh"}},
            "added_at": "2026-10-31 00:00:00"
        }
        vault["accounts"]["acc2@example.com"] = {
            "email": "acc2@example.com",
            "name": "Account Two",
            "auth_data": {"auth_mode": "chatgpt", "tokens": {"access_token": "test-access", "refresh_token": "test-refresh"}},
            "added_at": "2026-10-31 00:00:00"
        }
        self.manager._save_vault(vault)

        accounts = self.manager.list_accounts()
        emails = [a["email"] for a in accounts]
        self.assertIn("acc1@example.com", emails)
        self.assertIn("acc2@example.com", emails)

        # Switch to acc2
        res = self.manager.switch_account("acc2@example.com")
        self.assertTrue(res["success"])
        self.assertEqual(res["email"], "acc2@example.com")

class TestProjectManager(unittest.TestCase):
    def setUp(self):
        self.pm = ProjectManager()

    def test_active_project(self):
        proj = self.pm.get_active_project()
        self.assertTrue(proj.exists())
        self.assertTrue(proj.is_dir())

    def test_list_known(self):
        projects = self.pm.list_known_projects()
        self.assertIsInstance(projects, list)
        self.assertGreater(len(projects), 0)

    def test_browse(self):
        info = self.pm.browse_directory()
        self.assertIn("current_path", info)
        self.assertIn("subdirectories", info)

class TestUsageTracker(unittest.TestCase):
    def test_local_sqlite_stats(self):
        tracker = UsageTracker()
        stats = tracker.get_local_stats()
        self.assertIn("total_turns", stats)
        self.assertIn("unique_threads", stats)
        # Should detect the user's existing turns
        self.assertGreaterEqual(stats["total_turns"], 0)

    def test_progress_bar(self):
        bar = UsageTracker._render_bar(80, 100, width=10)
        self.assertIn("80%", bar)
        self.assertIn("████████", bar)

    def test_format_report(self):
        tracker = UsageTracker()
        report = tracker.format_usage_report()
        self.assertIn("Uso do Codex", report)
        self.assertIn("Conta", report)

class TestKeyboards(unittest.TestCase):
    def test_keyboards_render(self):
        kb_main = main_menu_keyboard()
        self.assertIsNotNone(kb_main)
        
        kb_acc = accounts_keyboard([{"email": "test@test.com", "name": "Tester"}], active_email="test@test.com")
        self.assertIsNotNone(kb_acc)

        kb_appr = approval_keyboard("req-123")
        self.assertIsNotNone(kb_appr)

        self.assertEqual(len(path_hash("some/path")), 8)


class TestProtocolAndSecurity(unittest.TestCase):
    def test_vault_is_encrypted_at_rest(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("core.account_manager.ACCOUNTS_FILE", Path(directory) / "accounts.json"), patch.object(Config, "CODEX_AUTH_FILE", Path(directory) / "auth.json"):
                manager = AccountManager()
                manager._save_vault({"accounts": {"secret": {"token": "private-token"}}})
                self.assertNotIn("private-token", manager.accounts_file.read_text())
                self.assertEqual(manager._load_vault()["accounts"]["secret"]["token"], "private-token")

    def test_server_request_with_overlapping_id_is_not_mistaken_for_response(self):
        import threading
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        event = threading.Event()
        client._pending_responses["1"] = {"event": event, "response": None}
        client._dispatch_message({"id": 1, "method": "item/commandExecution/requestApproval", "params": {}})
        self.assertFalse(event.is_set())
        self.assertIn("1", client.pending_server_requests)

    def test_completion_does_not_finish_other_chats(self):
        from bot.handlers.chat_handlers import active_streams, register_stream_callbacks
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        register_stream_callbacks(client)
        active_streams.update({"a": {"is_complete": False}, "b": {"is_complete": False}})
        try:
            client.on_turn_completed("unknown", {})
            self.assertFalse(active_streams["a"]["is_complete"])
            client.on_turn_completed("a", {})
            self.assertTrue(active_streams["a"]["is_complete"])
            self.assertFalse(active_streams["b"]["is_complete"])
        finally:
            active_streams.clear()


class TestResumeFlow(unittest.IsolatedAsyncioTestCase):
    async def test_failed_resume_does_not_change_selection(self):
        from bot.handlers.chat_handlers import _activate_resumed_thread, _resume_error
        class Client:
            def resume_thread(self, thread_id):
                raise RuntimeError("already has an active writer")
        with tempfile.TemporaryDirectory() as directory, patch.object(config, "STATE_FILE", Path(directory) / "state.json"):
            state = Config.load_state()
            state["active_thread_id"] = "existing"
            Config.save_state(state)
            with self.assertRaises(RuntimeError):
                await _activate_resumed_thread(Client(), "busy")
            self.assertEqual(Config.load_state()["active_thread_id"], "existing")
            text, keyboard = _resume_error(RuntimeError("already has an active writer"), "busy")
            self.assertIn("cópia", text)
            self.assertEqual(keyboard.inline_keyboard[0][0].callback_data, "thread:fork:busy")

    async def test_resume_uses_original_project(self):
        from bot.handlers.chat_handlers import _activate_resumed_thread
        class Client:
            def resume_thread(self, thread_id):
                return {"cwd": "C:/DEV/example", "model": "model-live", "thread": {"name": "Example"}}
        with tempfile.TemporaryDirectory() as directory, patch.object(config, "STATE_FILE", Path(directory) / "state.json"):
            await _activate_resumed_thread(Client(), "session")
            state = Config.load_state()
            self.assertEqual(state["active_chats"]["session"]["project_dir"], "C:/DEV/example")
            self.assertEqual(state["active_chats"]["session"]["model"], "model-live")


class TestProjectMenu(unittest.IsolatedAsyncioTestCase):
    async def test_project_button_opens_project_menu(self):
        from bot.handlers.chat_handlers import chat_callback_query
        update = MagicMock()
        update.callback_query.data = "menu:projects"
        update.callback_query.answer = AsyncMock()
        with patch("bot.handlers.chat_handlers._check_auth", return_value=True), patch("bot.handlers.project_handlers.projects_command", new_callable=AsyncMock) as projects:
            await chat_callback_query(update, MagicMock(), MagicMock())
            projects.assert_awaited_once()

    def test_projects_are_accessible_beyond_first_page(self):
        from bot.keyboards import projects_keyboard
        projects = [{"name": f"Project {i}", "path": f"C:/test/{i}"} for i in range(10)]
        first = projects_keyboard(projects, 0)
        second = projects_keyboard(projects, 1)
        self.assertTrue(any(button.callback_data == "proj:page:1" for row in first.inline_keyboard for button in row))
        self.assertTrue(any("Project 9" in button.text for row in second.inline_keyboard for button in row))


class TestLiveUsage(unittest.TestCase):
    def test_percent_and_credits_follow_real_protocol(self):
        client = MagicMock()
        client.read_rate_limits.return_value = {
            "rateLimits": {"planType": "plus", "primary": {"usedPercent": 6, "windowDurationMins": 300, "resetsAt": 1793484870}, "secondary": {"usedPercent": 96, "windowDurationMins": 10080, "resetsAt": None}, "credits": {"balance": "2", "unlimited": False}},
            "rateLimitResetCredits": {"availableCount": 1},
        }
        account = MagicMock()
        account.get_active_account.return_value = {"email": "test@example.com"}
        tracker = UsageTracker(client, account)
        with patch.object(tracker, "get_local_stats", return_value={"turns_today": 1, "turns_24h": 2, "total_turns": 3, "unique_threads": 1}):
            report = tracker.format_usage_report()
        self.assertIn("6% usado · 94% restante", report)
        self.assertIn("96% usado · 4% restante", report)
        self.assertIn("Saldo de créditos: 2", report)
        self.assertIn("Créditos de renovação: 1", report)
        self.assertNotIn("0/0", report)

    def test_missing_limits_are_not_reported_as_zero(self):
        client = MagicMock()
        client.read_rate_limits.side_effect = RuntimeError("offline")
        account = MagicMock()
        account.get_active_account.return_value = None
        tracker = UsageTracker(client, account)
        report = tracker.format_usage_report()
        self.assertIn("Não foi possível consultar", report)
        self.assertNotIn("0/0", report)


class TestAccessKey(unittest.TestCase):
    def test_persistent_unlock_and_key_rotation(self):
        from core.access_key import AccessGate, create_key
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "key.json"
            key = create_key(path)
            now = [100.0]
            gate = AccessGate(path, lambda: now[0])
            self.assertFalse(gate.is_unlocked(123))
            self.assertTrue(gate.unlock(123, key)[0])
            self.assertTrue(gate.is_unlocked(123))
            path.write_text(json.dumps({"key": "x" * 64}))
            self.assertFalse(gate.is_unlocked(123))
            self.assertTrue(gate.unlock(123, "x" * 64)[0])
            now[0] += 10**9
            self.assertTrue(AccessGate(path, lambda: now[0]).is_unlocked(123))
            gate.lock(123)
            self.assertFalse(gate.is_unlocked(123))

    def test_rate_limit_and_missing_key_fail_closed(self):
        from core.access_key import AccessGate, create_key, LOCKOUT_SECONDS
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "key.json"
            key = create_key(path)
            now = [100.0]
            gate = AccessGate(path, lambda: now[0])
            for _ in range(5):
                self.assertFalse(gate.unlock(123, "wrong")[0])
            self.assertFalse(gate.unlock(123, key)[0])
            now[0] += LOCKOUT_SECONDS
            self.assertTrue(gate.unlock(123, key)[0])
            path.unlink()
            self.assertFalse(gate.is_unlocked(123))


class TestTurnPermissions(unittest.TestCase):
    def test_turn_ignores_legacy_permissions_even_in_resumed_thread(self):
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        client.send_request = MagicMock(return_value={})
        for sandbox, approval in ((None, None), ("read-only", "on-request"), ("danger-full-access", "never")):
            with self.subTest(sandbox=sandbox, approval=approval):
                client.start_turn("thread", text_input="test", sandbox=sandbox, approval_policy=approval)
                params = client.send_request.call_args.args[1]
                self.assertEqual(params["sandboxPolicy"], {"type": "workspaceWrite", "networkAccess": False})
                self.assertEqual(params["approvalPolicy"], "on-request")

    def test_create_resume_and_fork_replace_historical_permissions(self):
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        client.send_request = MagicMock(return_value={"thread": {"id": "thread"}})
        client.start_thread(cwd="C:/DEV", sandbox="read-only", approval_policy="on-request")
        client.resume_thread("thread")
        client.fork_thread("thread")
        for call in client.send_request.call_args_list:
            self.assertEqual(call.args[1]["sandbox"], "workspace-write")
            self.assertEqual(call.args[1]["approvalPolicy"], "on-request")

    def test_saved_restrictions_are_migrated_without_losing_conversations(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(config, "STATE_FILE", Path(directory) / "state.json"):
            original = {"sandbox": "danger-full-access", "approval_policy": "never",
                        "active_thread_id": "old-chat", "active_chats": {"old-chat": {"name": "DEV"}},
                        "drafts": {"draft": {"parts": [{"text": "keep me"}]}}}
            config.STATE_FILE.write_text(json.dumps(original), encoding="utf-8")
            state = Config.load_state()
            self.assertEqual(state["sandbox"], "workspace-write")
            self.assertEqual(state["approval_policy"], "on-request")
            self.assertEqual(state["active_chats"], original["active_chats"])
            self.assertEqual(state["drafts"], original["drafts"])
            state.update(sandbox="read-only", approval_policy="on-request")
            Config.save_state(state)
            saved = json.loads(config.STATE_FILE.read_text(encoding="utf-8"))
            self.assertEqual(saved["sandbox"], "workspace-write")
            self.assertEqual(saved["approval_policy"], "on-request")
            self.assertEqual(saved["active_thread_id"], "old-chat")


class TestChatTitles(unittest.IsolatedAsyncioTestCase):
    async def test_latest_real_title_and_server_fallback(self):
        from bot.handlers.chat_handlers import _chat_titles
        client = MagicMock()
        client.read_thread.return_value = {"thread": {"name": "Outro título"}}
        sessions = [{"id": "one", "thread_name": "Título novo"}, {"id": "one", "thread_name": "Título antigo"}]
        with patch("bot.handlers.chat_handlers.get_recent_sessions", return_value=sessions):
            titles = await _chat_titles({"one": {}, "two": {}}, client)
        self.assertEqual(titles, {"one": "Título novo", "two": "Outro título"})
        client.read_thread.assert_called_once_with("two", False)


class TestCompactStreaming(unittest.TestCase):
    def test_command_output_hidden_and_final_message_preserved(self):
        from bot.handlers.chat_handlers import active_streams, register_stream_callbacks, _progress_text
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        register_stream_callbacks(client)
        active_streams["test"] = {"text": "", "is_complete": False}
        try:
            client._handle_notification("item/started", {"threadId": "test", "item": {"type": "commandExecution"}})
            client._handle_notification("item/commandExecution/outputDelta", {"threadId": "test", "delta": "secret command dump"})
            self.assertNotIn("secret command dump", _progress_text(active_streams["test"]))
            client._handle_notification("item/reasoning/summaryTextDelta", {"threadId": "test", "delta": "Analisando o projeto"})
            self.assertIn("Analisando o projeto", _progress_text(active_streams["test"]))
            client._handle_notification("item/completed", {"threadId": "test", "item": {"type": "agentMessage", "phase": "final_answer", "text": "Feito."}})
            self.assertEqual(active_streams["test"]["final_message"], "Feito.")
        finally:
            active_streams.pop("test", None)

    def test_format_escapes_html_and_formats_code(self):
        from bot.handlers.chat_handlers import _format_telegram_html
        result = _format_telegram_html("**Feito** <script> `x`\n```python\nprint(1)\n```")
        self.assertIn("<b>Feito</b>", result)
        self.assertIn("&lt;script&gt;", result)
        self.assertIn("<code>x</code>", result)
        self.assertIn("<pre>print(1)\n</pre>", result)


class TestModelCommand(unittest.IsolatedAsyncioTestCase):
    async def test_model_picker_uses_current_chat_and_live_models(self):
        from bot.handlers.chat_handlers import model_command
        update = MagicMock()
        update.message.reply_text = AsyncMock()
        client = MagicMock()
        client.list_models.return_value = [{"id": "model-new", "displayName": "Model New"}]
        state = {"active_thread_id": "chat-a", "active_chats": {"chat-a": {"model": "model-old"}}}
        with patch("bot.handlers.chat_handlers._check_auth", return_value=True), patch.object(Config, "load_state", return_value=state):
            await model_command(update, MagicMock(), client)
        args, kwargs = update.message.reply_text.call_args
        self.assertIn("model-old", args[0])
        self.assertIn("próxima resposta", args[0])
        self.assertEqual(kwargs["reply_markup"].inline_keyboard[0][0].callback_data, "mset:model:chat-a:model-new")
        client.list_models.assert_called_once()


class TestConversationStatus(unittest.TestCase):
    def test_running_unread_completed_and_restart_status(self):
        from bot.handlers.chat_handlers import _conversation_status, active_streams
        try:
            active_streams["a"] = {"is_complete": False}
            self.assertEqual(_conversation_status("a", {"unread": True})[0], "⏳🔴")
            self.assertEqual(_conversation_status("b", {"last_status": "completed", "unread": True})[0], "🔴")
            self.assertEqual(_conversation_status("b", {"last_status": "completed", "unread": False})[0], "✅")
            self.assertEqual(_conversation_status("b", {"last_status": "running"})[0], "⚠️")
            self.assertEqual(_conversation_status("b", {"last_status": "failed"})[0], "❌")
        finally:
            active_streams.pop("a", None)

    def test_completion_has_specific_read_button(self):
        from bot.keyboards import conversation_keyboard
        keyboard = conversation_keyboard("chat-id", unread=True)
        self.assertEqual(keyboard.inline_keyboard[0][0].callback_data, "mchat:read:chat-id")


class TestAccountSafety(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        with patch("core.account_manager.ACCOUNTS_FILE", Path(self.tempdir.name) / "vault.json"), patch.object(Config, "CODEX_AUTH_FILE", Path(self.tempdir.name) / "auth.json"):
            self.manager = AccountManager()

    def test_empty_test_accounts_are_not_selectable(self):
        self.manager._save_vault({"active_account": None, "accounts": {"fake": {"auth_data": {"tokens": {}}}}})
        self.assertEqual(self.manager.list_accounts(), [])
        with self.assertRaises(ValueError):
            self.manager.switch_account("fake")
        self.assertFalse(self.manager.auth_file.exists())

    def test_callback_rejects_unrelated_state_and_missing_login(self):
        with self.assertRaises(ValueError):
            self.manager.process_callback("ac_fake")
        from core.login_session import CodexLoginSession
        session = CodexLoginSession()
        session.client = MagicMock()
        session.client.process.poll.return_value = None
        session.state = "real-state"
        session.redirect_uri = "http://127.0.0.1:1455/auth/callback"
        session.deadline = time.monotonic() + 600
        self.manager._login_session = session
        with self.assertRaises(ValueError):
            self.manager.process_callback("http://127.0.0.1:1455/auth/callback?code=ac_fake&state=wrong-state")


class TestAccountHandlers(unittest.IsolatedAsyncioTestCase):
    async def test_switch_is_blocked_while_turn_running(self):
        from bot.handlers.auth_handlers import account_callback_query
        from bot.handlers.chat_handlers import active_streams
        update = MagicMock()
        update.callback_query.answer = AsyncMock()
        update.callback_query.edit_message_text = AsyncMock()
        update.callback_query.data = "acc:switch:abc"
        active_streams["ongoing"] = {"is_complete": False}
        try:
            with patch.object(Config, "is_user_allowed", return_value=True), patch("bot.handlers.auth_handlers.get_email_by_hash", return_value="someone@example.com"), patch("bot.handlers.auth_handlers.account_manager.switch_account") as switch:
                await account_callback_query(update, MagicMock())
                switch.assert_not_called()
                self.assertIn("Aguarde", update.callback_query.edit_message_text.call_args.args[0])
        finally:
            active_streams.pop("ongoing", None)

if __name__ == "__main__":
    unittest.main()


class TestConversationContext(unittest.IsolatedAsyncioTestCase):
    async def test_recent_context_and_supported_effort(self):
        from bot.handlers.chat_handlers import _context_text, _reasoning_levels
        client = MagicMock()
        client.read_thread.return_value = {"thread": {"name": "Projeto", "turns": [{"items": [
            {"type": "userMessage", "content": [{"type": "text", "text": "Corrija o login"}]},
            {"type": "agentMessage", "text": "Vou investigar"}]}]}}
        with patch.object(Config, "load_state", return_value={"model": "m"}):
            text = await _context_text(client, "thread-id")
        self.assertIn("Corrija o login", text)
        self.assertIn("Vou investigar", text)
        self.assertEqual(_reasoning_levels([{ "id": "m", "supportedReasoningEfforts": [{"reasoningEffort": "high"}]}], "m"), ["high"])

    def test_effort_is_sent_on_turn(self):
        from core.codex_app_server import CodexAppServerClient
        client = CodexAppServerClient()
        client.send_request = MagicMock(return_value={})
        client.start_turn("thread", text_input="oi", effort="high")
        self.assertEqual(client.send_request.call_args.args[1]["effort"], "high")
