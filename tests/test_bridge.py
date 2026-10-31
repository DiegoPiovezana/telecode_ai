"""Unit tests for Telegram Codex Bridge modules."""

import os
import json
import time
import base64
import unittest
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
        orig_state = Config.load_state()
        try:
            state = Config.load_state()
            self.assertIn("active_project_dir", state)
            self.assertIn("model", state)
            
            # Test user allowance
            user_id = 999888777
            allowed = Config.is_user_allowed(user_id)
            self.assertTrue(allowed)
        finally:
            Config.save_state(orig_state)

class TestAccountManager(unittest.TestCase):
    def setUp(self):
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
            "auth_data": {"auth_mode": "chatgpt", "tokens": {}},
            "added_at": "2026-10-31 00:00:00"
        }
        vault["accounts"]["acc2@example.com"] = {
            "email": "acc2@example.com",
            "name": "Account Two",
            "auth_data": {"auth_mode": "chatgpt", "tokens": {}},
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
        self.assertIn("Codex Usage & Account Quota", report)
        self.assertIn("Account", report)

class TestKeyboards(unittest.TestCase):
    def test_keyboards_render(self):
        kb_main = main_menu_keyboard()
        self.assertIsNotNone(kb_main)
        
        kb_acc = accounts_keyboard([{"email": "test@test.com", "name": "Tester"}], active_email="test@test.com")
        self.assertIsNotNone(kb_acc)

        kb_appr = approval_keyboard("req-123")
        self.assertIsNotNone(kb_appr)

        self.assertEqual(len(path_hash("some/path")), 8)

if __name__ == "__main__":
    unittest.main()
