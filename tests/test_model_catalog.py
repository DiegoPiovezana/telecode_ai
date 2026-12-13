"""Model discovery must follow the active account rather than a fixed catalog."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.codex_app_server import CodexAppServerClient


class TestModelCatalog(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.client = CodexAppServerClient(codex_home=self.home)
        self.write_token("account-one")

    def write_token(self, token):
        (self.home / "auth.json").write_text(
            json.dumps({"tokens": {"access_token": token}}), encoding="utf-8"
        )

    @patch("core.codex_app_server.requests.get")
    def test_account_catalog_filters_hidden_and_preserves_future_models(self, get):
        response = get.return_value
        response.json.return_value = {"models": [
            {"slug": "future-model", "display_name": "Future Model", "visibility": "list",
             "supported_reasoning_levels": [{"effort": "high", "description": "More thought"}],
             "default_reasoning_level": "high"},
            {"slug": "internal-model", "display_name": "Internal", "visibility": "hide"},
        ]}
        models = self.client._list_account_models()
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], "future-model")
        self.assertEqual(models[0]["model"], "future-model")
        self.assertEqual(models[0]["displayName"], "Future Model")
        self.assertEqual(models[0]["supportedReasoningEfforts"], [
            {"reasoningEffort": "high", "description": "More thought"}
        ])
        self.assertEqual(models[0]["defaultReasoningEffort"], "high")
        response.raise_for_status.assert_called_once()
        self.assertEqual(get.call_args.args[0], "https://api.openai.com/v1/models")
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer account-one")
        self.assertEqual(get.call_args.kwargs["timeout"], 15)

    @patch("core.codex_app_server.requests.get")
    def test_account_switch_reads_fresh_credentials(self, get):
        get.return_value.json.return_value = {"models": []}
        self.client._list_account_models()
        self.write_token("account-two")
        self.client._list_account_models()
        self.assertEqual([
            call.kwargs["headers"]["Authorization"] for call in get.call_args_list
        ], ["Bearer account-one", "Bearer account-two"])

    def test_live_account_catalog_takes_precedence_over_rpc(self):
        live = [{"id": "new-release", "displayName": "New release"}]
        with patch.object(self.client, "_list_account_models", return_value=live), \
                patch.object(self.client, "_list_rpc_models") as rpc:
            self.assertEqual(self.client.list_models(), live)
            rpc.assert_not_called()

    def test_rpc_fallback_reads_all_pages(self):
        pages = [
            {"data": [{"id": "first"}], "nextCursor": "next-page"},
            {"data": [{"id": "second"}], "nextCursor": None},
        ]
        with patch.object(self.client, "_list_account_models", side_effect=RuntimeError("unavailable")), \
                patch.object(self.client, "send_request", side_effect=pages) as send:
            self.assertEqual(self.client.list_models(), [{"id": "first"}, {"id": "second"}])
        self.assertEqual(send.call_count, 2)
        for call in send.call_args_list:
            self.assertEqual(call.args[0], "model/list")
            self.assertEqual(call.args[1]["limit"], 100)
            self.assertIs(call.args[1]["includeHidden"], False)
        self.assertEqual(send.call_args_list[1].args[1]["cursor"], "next-page")

    def test_repeated_rpc_cursor_fails_instead_of_looping(self):
        with patch.object(self.client, "send_request", return_value={
            "data": [{"id": "first"}], "nextCursor": "same"
        }) as send:
            with self.assertRaises(RuntimeError):
                self.client._list_rpc_models()
        self.assertLessEqual(send.call_count, 3)

    def test_failed_refresh_never_returns_previous_account_models(self):
        with patch.object(self.client, "_list_account_models", side_effect=[
            [{"id": "old-account-model"}], RuntimeError("unavailable")
        ]), patch.object(self.client, "_list_rpc_models", side_effect=RuntimeError("unavailable")):
            self.assertEqual(self.client.list_models(), [{"id": "old-account-model"}])
            self.assertEqual(self.client.list_models(), [])

    @patch("core.codex_app_server.requests.get")
    def test_http_error_is_propagated_for_fallback(self, get):
        get.return_value.raise_for_status.side_effect = RuntimeError("forbidden")
        with self.assertRaises(RuntimeError):
            self.client._list_account_models()
        get.return_value.json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
