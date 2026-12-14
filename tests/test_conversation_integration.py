"""Integração de ida e volta, sem credenciais ou conversas reais."""

import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

from test_codex_queue_integration import CLI, offline_app, serve_model
from test_desktop_usage import Account
from config import Config
from core.access_key import AccessGate
from core.account_desktop import AccountDesktop
from core.conversation_routes import project_key
from core.conversation_rpc import ConversationRPC
from core.desktop_outbox import Outbox
from core.desktop_profiles import login
from core.usage_profiles import identify, scope_for, write_catalog
from core.usage_rpc import clean_environment, run_profile


@unittest.skipUnless(os.environ.get("TELECODEAI_CODEX_INTEGRATION") == "1", "requer Codex local e loopback")
class ConversationIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_desktop_to_selected_profile_and_back(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        desktop = base / ".codex"
        desktop.mkdir()
        worker = base / "worker"
        worker.mkdir()
        project = base / "project"
        project.mkdir()
        calls = []
        http, port = await serve_model(calls)
        await self.enterAsyncContext(http)
        for home in (desktop, worker):
            (home / "config.toml").write_text(
                'model = "gpt-5.4"\nmodel_provider = "localtest"\n'
                'approval_policy = "on-request"\nsandbox_mode = "read-only"\n'
                '[model_providers.localtest]\nname = "Test"\nwire_api = "responses"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
                encoding="utf-8")
        original = (desktop / "config.toml").read_bytes()

        async with offline_app(desktop) as first:
            tid = (await first.call("thread/start", {"cwd": str(project)}))["thread"]["id"]
            await first.call("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "original-test"}]})
            event = await first.wait_for(method="turn/completed")
            self.assertEqual(event["params"]["turn"]["status"], "completed")

        self.enterContext(patch.object(Config, "TELEGRAM_BOT_TOKEN", "111:test"))
        self.enterContext(patch("core.usage_profiles.usage_root", return_value=base))
        self.enterContext(patch("core.conversation_rpc.PROVIDER", "localtest"))
        self.enterContext(patch.object(Path, "home", return_value=base))
        account = Account("B")
        account.data["ordinaryUsageAllowed"] = True
        gate = AccessGate(base / "pair.json")
        gate.pair(42, desktop_identity="owner")
        tag = identify(gate, 42, await login(account))
        key = "a" * 32
        write_catalog(gate, 42, scope_for(gate, 42), {
            tag: {"profile": key, "label": "exe***lo@example.test", "kind": "business",
                  "projects": [project_key(project)]},
        })

        def options(home):
            self.assertEqual(home, worker)
            return [str(CLI), "app-server", "--stdio"], dict(clean_environment(), CODEX_HOME=str(home))

        class OfflineSession(ConversationRPC):
            async def call(self, method, params):
                if method.startswith("account"):
                    return await account.call(method, params)
                return await super().call(method, params)

        @asynccontextmanager
        async def channel(profile_id):
            self.assertEqual(profile_id, key)
            async with run_profile(worker, OfflineSession, conversation=True) as rpc:
                yield rpc

        self.enterContext(patch("core.usage_rpc.process_options", options))
        self.enterContext(patch("core.account_desktop.profile_connection", channel))
        guard = AsyncMock()
        service = AccountDesktop(project, True, gate=gate, outbox=Outbox(base / "test.sqlite"),
                                 worker=channel, handoff=guard)
        await service.choose(42, service.routes(42)[0])
        view, _, body, _ = await service.history(42, tid)
        self.assertEqual(view.method, "turn/start")
        self.assertIn("original-test", body)
        client_id = await service.send(42, view, "telegram-test")
        if service.running:
            await asyncio.wait_for(service.running[1], timeout=35)
        self.assertGreaterEqual(guard.await_count, 2)
        self.assertEqual(await service.status(42, tid, client_id), ("completed", "sintetico-2"))
        self.assertFalse(service.outbox.busy())
        self.assertEqual(len(calls), 2)
        for value in (b"original-test", b"sintetico-1", b"telegram-test"):
            self.assertIn(value, calls[1])
        self.assertEqual((desktop / "config.toml").read_bytes(), original)
        self.assertEqual(len(list(desktop.rglob("rollout-*.jsonl"))), 1)
        self.assertFalse(list(worker.rglob("rollout-*.jsonl")))

        async with offline_app(desktop) as back:
            resumed = await back.call("thread/resume", {"threadId": tid, "excludeTurns": True})
            self.assertEqual(resumed["thread"]["id"], tid)
            await back.call("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "desktop-test"}]})
            last = await back.wait_for(method="turn/completed")
            self.assertEqual(last["params"]["turn"]["status"], "completed")
            turns = await back.call("thread/turns/list", {"threadId": tid, "itemsView": "full", "limit": 5})
            self.assertEqual(len(turns["data"]), 3)
            self.assertIn(client_id, json.dumps(turns))
        self.assertEqual(len(calls), 3)
        for value in (b"original-test", b"sintetico-1", b"telegram-test", b"sintetico-2", b"desktop-test"):
            self.assertIn(value, calls[2])
