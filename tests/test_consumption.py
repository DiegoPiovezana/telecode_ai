"""Previsão local e edição integral no privado, sem Codex nem Telegram reais."""
from datetime import datetime
import time
import unittest

import test_desktop_menu as menu
from bot.desktop_alerts import Alerts
from core.consumption import FORMAT, configure, current, estimate, observed, parse
from core.desktop_rpc import DesktopError
from core.usage_profiles import list_accounts, read_catalog, write_catalog


class Consumption(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    click = menu.TelegramMenu.click
    keys = staticmethod(menu.TelegramMenu.keys)
    enable_switch = menu.TelegramMenu.enable_switch
    enter = menu.TelegramMenu.enter

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.ctx.application.bot = self.bot
        self.args = self.gate, 42, self.scope
        self.row = self.accounts[1]

    async def options(self):
        options = await self.click(self.keys(await self.command("/accounts"))["⚙️ Opções de contas"])
        page = await self.click(self.keys(options)["🎯 Prazos de consumo"])
        return self.keys(await self.click(next(v for k, v in self.keys(page).items() if "Business" in k)))

    async def test_only_telegram(self):
        await self.click((await self.options())["📅 Data fixa"])
        stamp = datetime.fromtimestamp(time.time() + 7200).strftime(FORMAT)
        self.assertIn(stamp, (await self.command(stamp)).args[0])
        self.assertEqual(current(*self.args, self.row.tag), parse("fixed", stamp, time.time()))
        await self.click((await self.options())["🔁 Antecipação recorrente"])
        self.assertIn("24h antes", (await self.command("24")).args[0])
        self.assertEqual(current(*self.args, self.row.tag), ["lead", 24])
        self.assertIsNone(current(*self.args, self.accounts[0].tag))
        await self.click((await self.options())["Remover prazo"])
        self.assertIsNone(current(*self.args, self.row.tag))
        self.b.start_turn.assert_not_called()

    async def test_stale_cancel_and_validation(self):
        for value in ("168", "-1", "0", "x"):
            with self.assertRaises(DesktopError):
                parse("lead", value, 0)
        with self.assertRaises(DesktopError):
            parse("fixed", "30/02/2030 20:00", time.time())
        prompt = await self.click((await self.options())["📅 Data fixa"])
        await self.click(self.keys(prompt)["Cancelar"])
        self.assertNotIn("editing_deadline", self.ctx.user_data)
        await self.click((await self.options())["🔁 Antecipação recorrente"])
        configure(*self.args, self.row, None, "lead", "10")
        self.assertIn("Nada alterado", (await self.command("20")).args[0])
        self.assertEqual(current(*self.args, self.row.tag), ["lead", 10])
        self.b.start_turn.assert_not_called()

    async def test_alert_once_even_on_restart(self):
        configure(*self.args, self.row, None, "lead", "24")
        notices = []
        self.data["capacity_notice"] = notices.append
        for _ in range(2):
            monitor = self.data["alerts"] = Alerts(self.ctx.application)
            await monitor.quotas(42, self.scope)
            await monitor.deliver(42, self.scope)
        self.bot.send_message.assert_awaited_once()
        msg = self.bot.send_message.await_args.kwargs
        self.assertTrue(msg["protect_content"])
        self.assertEqual(msg["chat_id"], 42)
        self.assertIn("Risco", msg["text"])
        self.assertIn("Sobra prevista", msg["text"])
        self.assertEqual(len(notices), 1)
        self.assertRegex(notices[0], r"^SURPLUS\|[0-9]+$")
        self.assertNotIn("@", msg["text"])

    async def test_cancel_pending_alert(self):
        plan = configure(*self.args, self.row, None, "lead", "24")
        monitor = self.data["alerts"] = Alerts(self.ctx.application)
        await monitor.quotas(42, self.scope)
        self.assertTrue(monitor.pending)
        configure(*self.args, self.row, plan, "off", "")
        await monitor.deliver(42, self.scope)
        self.bot.send_message.assert_not_called()

    async def test_priority_and_switch(self):
        catalog = read_catalog(*self.args)
        server = self.sessions["3"*32] = menu.fixtures.Server("B", self.root)
        server.user = "seat-3"
        identity = await menu.fixtures.login(server)
        tag = menu.fixtures.identify(self.gate, 42, identity)
        catalog[tag] = dict(profile="3"*32, label=identity.label, kind=identity.workspace_type)
        write_catalog(*self.args, catalog)
        await self.service.permission(42, self.service.routes(42)[2], True)
        configure(*self.args, list_accounts(*self.args)[2], None, "lead", "24")
        page = await self.enable_switch()
        self.assertIn("Próxima conta · Conta 3", page.args[0])
        self.assertEqual(self.service.route.number, 2)
        self.b.data["rateLimitsByLimitId"]["codex"]["primary"]["usedPercent"] = 100
        await self.enter()
        await self.command("novo")
        self.assertEqual(self.service.route.number, 3)

    async def test_fixed_and_recurring(self):
        now = int(time.time())
        week = self.b.data["rateLimitsByLimitId"]["codex"]["primary"]
        end = week["resetsAt"]
        configure(*self.args, self.row, None, "fixed", datetime.fromtimestamp(end + 600).strftime(FORMAT))
        def read():
            return observed(*self.args, self.row.tag, self.b.data, now)
        self.assertEqual(read().target, end)
        week["resetsAt"] += 604800
        self.assertEqual(read().target, end + 604800)
        self.assertIsNone(current(*self.args, self.row.tag))
        configure(*self.args, self.row, None, "lead", "24")
        self.assertEqual(read().target, end + 604800 - 86400)
        week["resetsAt"] = now + 3600
        self.assertIn("vencido", read().risk)

    async def test_tamper(self):
        import sqlite3
        from contextlib import closing
        from core.usage_profiles import catalog_path
        configure(*self.args, self.row, None, "lead", "24")
        path = catalog_path(self.scope).with_suffix(".pace.sqlite")
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE pace SET payload='{}' WHERE tag=?", (self.row.tag,))
        with self.assertRaises(DesktopError):
            current(*self.args, self.row.tag)
        status = observed(*self.args, self.row.tag, self.b.data, time.time())
        self.assertIsNone(status.target)
        self.assertTrue(status.eligible)

    def test_estimate(self):
        state = {}
        for i in range(4):
            result = estimate(state, 100 - 10*i, 604800, i*7200)
        self.assertEqual(result, (20, True))
        self.assertEqual(estimate(state, 99, 604800, 23000), (48, False))
        for i in range(49):
            result = estimate(state, 99, 604800, 23000 + i*900)
        self.assertEqual(result, (144, True))
        self.assertEqual(estimate(state, 80, 1209600, 70000), (48, False))
