"""Ambiente descartável. Nenhum pedido real ao Telegram."""
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop, ExtBot

from bot.security import SecureBot, screen
from core import security
from core.desktop_rpc import DesktopError
from windows import bridge


class Security(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.audit = security.Audit(base / "audit.sqlite")
        self.policy = security.Policy(1, audit=self.audit)
        self.enterContext(patch.object(security, "policy", self.policy))
        self.context = NS(bot_data={"desktop": NS(gate=NS(paired_user_id=lambda: 42))})
        self.msg = NS(text="não registrar conteúdo", forward_origin=None, sender_chat=None, via_bot=None)
        self.request = NS(message=self.msg, callback_query=None, effective_message=self.msg,
                          effective_user=NS(id=42, is_bot=False), effective_chat=NS(id=42, type="private"))

    async def test_audit_without_content_and_denied_identities(self):
        await screen(self.request, self.context)
        self.msg.forward_origin = True
        with self.assertRaises(ApplicationHandlerStop):
            await screen(self.request, self.context)
        self.request.effective_user.id = 77
        await screen(self.request, self.context)
        self.request.effective_chat.type = "group"
        await screen(self.request, self.context)
        self.assertEqual([r[1] for r in self.audit.history()],
                         ["deny_group", "deny_private", "deny_private", "private"])
        self.assertNotIn(self.msg.text.encode(), self.audit.path.read_bytes())
        with self.assertRaises(ValueError):
            self.audit.history(self.msg.text)
        self.assertIn("3 recusas", self.audit.summary()[0])

    def test_retention_and_invalid_levels(self):
        self.audit.history("pause")
        with closing(sqlite3.connect(self.audit.path)) as db, db:
            db.execute("INSERT INTO access VALUES(1,'private')")
        self.assertEqual(len(self.audit.history()), 1)
        with closing(sqlite3.connect(self.audit.path)) as db, db:
            db.executemany("INSERT INTO access VALUES(?,?)", [(int(time.time()),"group")]*510)
        self.assertEqual(len(self.audit.history()), 500)
        for level, end in [(3,0), (True,0), (-1,0), (2,0), (2,int(time.time())+1000)]:
            with self.assertRaises(ValueError):
                security.Policy(level, end)

    async def test_session_expiry_before_callback_turn_or_publication(self):
        policy = security.Policy(2, int(time.time())+900, self.audit)
        self.request.message = None
        self.request.callback_query = NS()
        with patch.object(security, "policy", policy):
            await screen(self.request, self.context)
            policy.deadline = time.monotonic()-1
            with self.assertRaises(ApplicationHandlerStop):
                await screen(self.request, self.context)
            with self.assertRaisesRegex(DesktopError, "expirada"):
                policy.require()
            with self.assertRaises(TelegramError):
                await SecureBot("123456:TEST")._do_post("editMessageText", {})
        self.assertEqual(self.audit.history()[0][1], "expired")

    async def test_protected_transport_including_rich_and_charts(self):
        client = SecureBot("123456:TEST")
        with patch.object(ExtBot, "_do_post", AsyncMock(return_value=True)) as request:
            for endpoint in ("sendRichMessage", "sendMessage", "sendPhoto", "sendDocument"):
                await client._do_post(endpoint, {"protect_content":False})
                self.assertTrue(request.await_args.args[1]["protect_content"])
            await client._do_post("getChat", {})
            self.assertNotIn("protect_content", request.await_args.args[1])

    def test_bridge_rejects_locked_or_expired_and_discards_pending_on_return(self):
        req = dict(action="run", token="123456:" + "x"*32, project=str(self.audit.path.parent),
                   input=True, options=dict(level=0, pause=-1, until=0, discard=True))
        with patch.dict(bridge.os.environ, TELECODEAI_INSTALLED="1"), \
                patch.object(bridge, "read_request", return_value=req), \
                patch.object(bridge, "AccessGate"), patch.object(bridge, "emit") as emit, \
                patch.object(bridge, "acquire_single_instance", return_value=True), \
                patch.object(bridge, "release_single_instance"), patch.object(bridge, "run_desktop") as run, \
                patch.object(bridge.Config, "TELEGRAM_BOT_TOKEN", ""), patch.object(bridge.logging, "disable"):
            bridge.main()
            emit.assert_called_with("BLOCKED")
            run.assert_not_called()
            req["options"].update(level=2, pause=0)
            with self.assertRaises(ValueError):
                bridge.main()
            run.assert_not_called()
            req["options"].update(level=1)
            bridge.main()
            self.assertTrue(run.call_args.kwargs["discard_pending"])
            self.assertEqual(security.policy.level, 1)
