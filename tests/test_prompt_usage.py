import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

import test_conversation_accounts as base
from core.conversation_rpc import ConversationRPC
from core.desktop_rpc import DesktopError
from core.prompt_usage import (Meter, FIELDS, choice, configure, pin_detail, save_meter, digest)
from core.consumption import record
from core.conversation_routes import project_key


def usage(n, last):
    def counts(value):
        return dict(zip(FIELDS, [value,value-2,1,2,1]))
    return dict(last=counts(last), total=counts(n), modelContextWindow=1000)


class Events(unittest.IsolatedAsyncioTestCase):
    async def test_event_boundary_and_total(self):
        rpc = ConversationRPC(None)
        rpc.bound = "chat"
        rpc.meter = Meter("client", "chat", ("sample", "high"))
        def event(tid, turn, n):
            return dict(method="thread/tokenUsage/updated", params=dict(threadId=tid, turnId=turn,
                                                                      tokenUsage=usage(n, 50)))
        rpc._receive = AsyncMock(side_effect=[
            event("other","a",300), event("chat","b",350),
            event("chat","a",500), event("chat","a",500), event("chat","a",580),
            dict(method="turn/completed",params=dict(threadId="chat", turn=dict(id="a",status="completed")))])
        await rpc.completed("a")
        self.assertEqual(rpc.meter.total[0], 130)
        self.assertIn("130 tokens", rpc.meter.text())
        rpc.meter.update(None)
        self.assertTrue(rpc.meter.partial)
        rpc.meter.update(usage(30,30))
        self.assertEqual(rpc.meter.total[0],160)

    async def test_rpc_options(self):
        rpc = ConversationRPC(None)
        rpc.ready, rpc.bound = True, "chat"
        rpc.turn_options = {"model":"sample","effort":"high"}
        rpc._request = AsyncMock(return_value=dict(turn=dict(id="test")))
        await rpc.start_turn("chat",str(uuid4()),"pedido")
        self.assertEqual(rpc._request.call_args.args[1]["model"], "sample")
        self.assertEqual(rpc._request.call_args.args[1]["effort"], "high")


class Session(unittest.IsolatedAsyncioTestCase):
    channel = base.Accounts.channel
    prepare = base.Accounts.prepare

    async def asyncSetUp(self):
        await base.Accounts.asyncSetUp(self)
        self.view = await self.prepare()
        self.args = self.service, 42, self.view, self.scope

    async def test_once_restores_fixed_and_stale_refused(self):
        configure(*self.args, ("sample","low"), "fixed", ())
        configure(*self.args, ("sample","high"), "once", choice(*self.args))
        with self.assertRaises(DesktopError):
            await self.service.send(42, self.view, "não enviar")
        self.b.start_turn.assert_not_called()
        self.b.models = AsyncMock(return_value={"data":[dict(model="sample",
            supportedReasoningEfforts=[dict(reasoningEffort="high")])]})
        view = (await self.service.history(42,"original"))[0]
        await self.service.send(42, view, "teste")
        if self.service.running:
            await self.service.running[1]
        self.assertEqual(self.b.turn_options,dict(model="sample",effort="high"))
        self.assertEqual(choice(*self.args), ("sample","low","fixed"))

    async def test_pin_rolling_scope_and_dedup(self):
        from time import time
        route = self.service.route
        meter = Meter("one", "original", ("sample","low"))
        meter.update(usage(120,120))
        meter.delta = 2
        save_meter(self.service, 42, self.view, route, meter, "turn")
        key = "stats:"+project_key(self.service.project)
        with record(self.gate,42,self.scope,key,time()) as state:
            state["files"] = {digest("original"): dict(rows=[
                [int(time()),digest("original/turn"),"sample","low",[120]],
                [int(time())-90000,"old","sample","low",[200]]])}
        text = pin_detail(self.service,42,self.scope,self.view,route.tag)
        self.assertIn("120 tk",text)
        self.assertIn("≈2%",text)
        self.assertNotIn("≈2%",pin_detail(self.service,42,self.scope,self.view,"other"))
