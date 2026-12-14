"""The bot must never fall back to the launching Codex app's profile."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from config import BASE_DIR, DATA_DIR, Config, resolve_bot_codex_home
from core.account_manager import AccountManager
from core.codex_app_server import CodexAppServerClient
from core.usage_tracker import UsageTracker


class TestEnvironmentIsolation(unittest.TestCase):
    def test_explicit_bot_profile_scopes_auth_state_and_vault_even_with_parent_home(self):
        with tempfile.TemporaryDirectory() as directory:
            bot_home = Path(directory) / "bot"
            principal = Path(directory) / "principal"
            environment = dict(os.environ, BOT_CODEX_HOME=str(bot_home), CODEX_HOME=str(principal),
                               DEFAULT_SANDBOX="danger-full-access", DEFAULT_APPROVAL_POLICY="never")
            result = subprocess.run([sys.executable, "-c", (
                "import json,config; print(json.dumps([str(config.Config.CODEX_HOME),"
                "str(config.Config.CODEX_AUTH_FILE),str(config.STATE_FILE),str(config.ACCOUNTS_FILE)]));"
                "assert config.Config.DEFAULT_SANDBOX == 'workspace-write';"
                "assert config.Config.DEFAULT_APPROVAL_POLICY == 'on-request'"
            )], env=environment, cwd=BASE_DIR, capture_output=True, text=True, check=True)
            paths = [Path(value) for value in json.loads(result.stdout)]
            self.assertEqual(paths[0], bot_home)
            self.assertEqual(paths[1], bot_home / "auth.json")
            self.assertEqual(paths[2], bot_home / "telegram-bridge" / "bot_state.json")
            self.assertEqual(paths[3], bot_home / "telegram-bridge" / "accounts.json")
            self.assertFalse(principal.exists())

    def test_empty_bot_setting_ignores_inherited_main_profile(self):
        with patch.dict(os.environ, {"BOT_CODEX_HOME": "", "CODEX_HOME": str(Path.home() / ".codex")}):
            self.assertEqual(resolve_bot_codex_home(), DATA_DIR / "codex-home")
        for value in (str(Path.home() / ".codex"), str(Path.home() / ".codex" / "telegram-bot")):
            with self.assertRaises(ValueError):
                resolve_bot_codex_home(value)

    def test_restarts_pin_home_sqlite_and_file_auth_without_inheriting_parent_credentials(self):
        with tempfile.TemporaryDirectory() as directory:
            bot_home = Path(directory) / "bot"
            inherited = {"CODEX_HOME": str(Path(directory) / "principal"),
                         "CODEX_SQLITE_HOME": str(Path(directory) / "principal-db"),
                         "CODEX_ACCESS_TOKEN": "parent-token", "OPENAI_API_KEY": "parent-key",
                         "OPENAI_FEDERATION_RULE_ID": "parent-rule", "OPENAI_IDENTITY_TOKEN_FILE": "parent-identity",
                         "CODEX_THREAD_ID": "parent-conversation", "TELEGRAM_BOT_TOKEN": "only-for-bot"}
            with patch.dict(os.environ, inherited), patch.object(Config, "CODEX_HOME", bot_home), \
                    patch("core.codex_app_server.subprocess.Popen") as spawn, \
                    patch("core.codex_app_server.threading.Thread"), \
                    patch.object(CodexAppServerClient, "initialize"), \
                    patch.object(CodexAppServerClient, "send_notification"), \
                    patch("core.codex_app_server.time.sleep"):
                client = CodexAppServerClient(config_overrides=['cli_auth_credentials_store="keyring"',
                    'sandbox_mode="danger-full-access"', 'approval_policy="never"'])
                try:
                    client.start()
                    client.restart()
                    self.assertEqual(spawn.call_count, 2)
                    for call in spawn.call_args_list:
                        environment = call.kwargs["env"]
                        self.assertEqual(environment["CODEX_HOME"], str(bot_home))
                        self.assertEqual(environment["CODEX_SQLITE_HOME"], str(bot_home))
                        self.assertNotIn("CODEX_ACCESS_TOKEN", environment)
                        self.assertNotIn("OPENAI_API_KEY", environment)
                        self.assertNotIn("OPENAI_FEDERATION_RULE_ID", environment)
                        self.assertNotIn("OPENAI_IDENTITY_TOKEN_FILE", environment)
                        self.assertNotIn("CODEX_THREAD_ID", environment)
                        self.assertNotIn("TELEGRAM_BOT_TOKEN", environment)
                        overrides = call.args[0]
                        self.assertGreater(overrides.index('sandbox_mode="workspace-write"'),
                                           overrides.index('sandbox_mode="danger-full-access"'))
                        self.assertGreater(overrides.index('approval_policy="on-request"'),
                                           overrides.index('approval_policy="never"'))
                        self.assertEqual(call.args[0][-4:], ["-c", 'cli_auth_credentials_store="file"',
                            "-c", "sqlite_home=" + json.dumps(bot_home.as_posix())])
                    self.assertEqual(os.environ["CODEX_HOME"], inherited["CODEX_HOME"])
                    self.assertEqual(os.environ["CODEX_ACCESS_TOKEN"], "parent-token")
                finally:
                    client.stop()

    def test_new_vault_and_history_do_not_import_legacy_desktop_accounts_or_sessions(self):
        from bot.handlers.chat_handlers import get_recent_sessions
        with tempfile.TemporaryDirectory() as directory:
            bot_home = Path(directory) / "bot"
            principal = Path(directory) / "principal"
            bot_home.mkdir()
            principal.mkdir()
            (bot_home / "session_index.jsonl").write_text(json.dumps({"id": "bot-chat"}) + "\n", encoding="utf-8")
            (principal / "session_index.jsonl").write_text(json.dumps({"id": "principal-chat"}) + "\n", encoding="utf-8")
            (principal / "auth.json").write_text(json.dumps({"tokens": {"access_token": "main-secret"}}), encoding="utf-8")
            with patch.object(Config, "CODEX_HOME", bot_home), \
                    patch.object(Config, "CODEX_AUTH_FILE", bot_home / "auth.json"), \
                    patch("core.account_manager.ACCOUNTS_FILE", bot_home / "telegram-bridge" / "accounts.json"), \
                    patch.dict(os.environ, {"CODEX_HOME": str(principal)}):
                manager = AccountManager()
                self.assertEqual(manager.list_accounts(), [])
                self.assertEqual([entry["id"] for entry in get_recent_sessions()], ["bot-chat"])
                self.assertEqual(UsageTracker(account_manager=manager).db_path, bot_home / "thread_history_1.sqlite")
                self.assertEqual(manager.auth_file, bot_home / "auth.json")
                self.assertNotIn("main-secret", manager.accounts_file.read_text())


if __name__ == "__main__":
    unittest.main()
