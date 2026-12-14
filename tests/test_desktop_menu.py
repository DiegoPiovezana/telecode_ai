"""Navegação privada do Desktop com contas e mensagens sintéticas."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import BotCommandScopeChat, BotCommandScopeDefault, MessageEntity
from telegram.error import BadRequest, NetworkError
from telegram.ext import ApplicationHandlerStop

import test_conversation_accounts as fixtures
from bot.access import authorize
from bot.desktop import dispatch
from bot.desktop_panels import MAX_READ_PANELS, PAGE_TTL, READ_TTL, panel
from bot.desktop_ui import body_pages, styled
from bot.desktop_usage import usage_command
from bot.private_menu import ActivePin, DESKTOP_COMMANDS, register_private
from core.desktop_rpc import DesktopError
from core.telegram_settings import names, preferences, rename
from core.usage_profiles import list_accounts


class TelegramMenu(unittest.IsolatedAsyncioTestCase):
    channel = fixtures.Accounts.channel
    prepare = fixtures.Accounts.prepare

    async def asyncSetUp(self):
        await fixtures.Accounts.asyncSetUp(self)
        await self.prepare()
        self.accounts = list_accounts(self.gate, 42, self.scope)
        self.bot = AsyncMock()
        self.bot.send_message.return_value = SimpleNamespace(message_id=700)
        self.bot.get_my_commands.return_value = []
        self.data = {"desktop": self.service, "private_commands": DESKTOP_COMMANDS,
                     "active_pin": ActivePin(self.bot, self.service)}
        self.ctx = SimpleNamespace(user_data={}, bot_data=self.data, bot=self.bot,
                                   application=SimpleNamespace(bot_data=self.data))
        self.message = SimpleNamespace(reply_text=AsyncMock())
        self.update = SimpleNamespace(callback_query=None, message=self.message, effective_message=self.message,
                                      effective_user=SimpleNamespace(id=42, is_bot=False),
                                      effective_chat=SimpleNamespace(type="private", id=42))

    async def command(self, text):
        self.message.text = text
        self.update.callback_query = None
        await dispatch(self.update, self.ctx)
        return self.message.reply_text.await_args

    @staticmethod
    def keys(call):
        return {key.text: key.callback_data for row in call.kwargs["reply_markup"].inline_keyboard for key in row}

    async def click(self, callback, mid=8):
        query = SimpleNamespace(data=callback, answer=AsyncMock(), edit_message_text=AsyncMock(),
                                message=SimpleNamespace(message_id=mid, chat_id=42, edit_text=AsyncMock()))
        self.update.callback_query = query
        await dispatch(self.update, self.ctx)
        return query.edit_message_text.await_args

    async def enter(self):
        return await self.click(self.keys(await self.command("/chats"))["Original"])

    async def test_menu_separate_from_chats_and_stable_after_restart(self):
        home = await self.command("/start")
        self.assertEqual(set(self.keys(home).values()), {"nav:chats", "nav:accounts", "nav:usage", "nav:help"})
        self.assertTrue(home.kwargs["entities"])
        self.assertTrue(home.kwargs["protect_content"])
        self.assertNotIn("Original", home.args[0])
        self.ctx.user_data.clear()
        chats = await self.click("nav:chats")
        self.assertIn("Original", self.keys(chats))
        self.assertIn("TeleCodeAI", (await self.click("nav:home")).args[0])
        self.assertIn("TeleCodeAI", (await self.command("/menu")).args[0])

    async def test_read_only_buttons_survive_new_panels_with_a_bounded_lifetime(self):
        with patch("bot.desktop_panels.time") as clock:
            clock.monotonic.return_value = 1
            cb = self.keys(await self.command("/chats"))["Original"]
            await self.command("/accounts")
            clock.monotonic.return_value += PAGE_TTL + 1
            self.assertIn("Mensagem original", (await self.click(cb)).args[0])
            self.assertIn("Mensagem original", (await self.click(cb)).args[0])
            clock.monotonic.return_value += READ_TTL
            self.assertIsNone(await self.click(cb))
            self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        for _ in range(MAX_READ_PANELS + 4):
            await panel(self.update, self.ctx, "Menu", [("item", ("read", "test", None, 0))])
        self.assertLessEqual(len(self.data["read_panels"]), MAX_READ_PANELS)

    async def test_read_cache_bound_to_account_and_no_confirmation_retained(self):
        cb = self.keys(await self.command("/chats"))["Original"]
        await self.click(cb)
        draft = await self.command("mensagem-privada")
        button = self.keys(draft)["Enviar e receber esta resposta"]
        self.assertNotIn("mensagem-privada", repr(self.data["read_panels"]))
        await self.command("/menu")
        await self.click(button)
        self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        await self.prepare(0)
        self.assertIsNone(await self.click(cb))
        self.assertFalse(self.service.outbox.busy())
        self.b.start_turn.assert_not_called()

    async def test_alias_prompt_never_sends_text_and_follows_account(self):
        accounts = await self.command("/accounts")
        aliases = await self.click(self.keys(accounts)["✏️ Apelidos"])
        cb = next(v for k, v in self.keys(aliases).items() if "Business" in k)
        self.assertNotIn("@", cb)
        await self.click(cb)
        reply = await self.command("Trabalho")
        self.assertIn("Trabalho", reply.args[0])
        self.assertEqual(self.service.route.name, "Trabalho")
        self.assertEqual(self.service.routes(42)[1].name, "Trabalho")
        self.assertEqual(self.service.routes(42)[0].name, "Conta 1")
        self.assertIn("Envio · Trabalho · Business", (await self.enter()).args[0])
        confirmation = await self.command("pedido")
        self.assertIn("Trabalho · Business", confirmation.args[0])
        self.assertNotIn("Conta 2", confirmation.args[0])
        self.assertFalse(self.service.outbox.busy())
        with patch("bot.desktop_usage.collect_usage", return_value=["Trabalho"]) as collect:
            await usage_command(self.update, self.ctx)
            await self.data["usage_task"]
            self.assertEqual(collect.await_args.kwargs["nicknames"], {self.accounts[1].tag: "Trabalho"})
        self.b.start_turn.assert_not_called()

    async def test_alias_validation_deduplication_and_new_pairing(self):
        a, b = self.accounts
        rename(self.gate, 42, self.scope, a, "Café")
        for invalid in ("", "A" * 21, "Conta 9", "nome\nfalso", "a@example.test", "cafe\u0301", "x\u202eZZ"):
            with self.subTest(name=invalid), self.assertRaises(DesktopError):
                rename(self.gate, 42, self.scope, b, invalid)
        self.assertEqual(names(self.gate, 42), {a.tag: "Café"})
        rename(self.gate, 42, self.scope, a, None)
        self.assertEqual(names(self.gate, 42), {})
        rename(self.gate, 42, self.scope, b, "Negócios")
        self.gate.pair(42, desktop_identity="owner")
        self.assertEqual(names(self.gate, 42), {})
        with self.assertRaises(DesktopError):
            rename(self.gate, 42, self.scope, b, "Antigo")

    async def test_tampering_cannot_select_another_pin_or_grant_permissions(self):
        rename(self.gate, 42, self.scope, self.accounts[0], "Casa")
        path = next(self.root.glob("*.telegram.json"))
        doc = json.loads(path.read_text())
        doc["values"]["pin"] = 888
        path.write_text(json.dumps(doc))
        with self.assertRaises(DesktopError):
            preferences(self.gate, 42, self.scope)
        self.assertEqual(list_accounts(self.gate, 42, self.scope), self.accounts)
        self.assertFalse(self.data["active_pin"].accepts(42, SimpleNamespace(message_id=888, chat_id=42)))

    async def test_commands_private_and_lock_revokes_them(self):
        self.bot.get_my_commands.return_value = ["legacy"]
        await register_private(self.bot, self.gate)
        self.bot.delete_my_commands.assert_awaited_once_with(scope=BotCommandScopeDefault())
        self.bot.set_my_commands.assert_awaited_once_with(DESKTOP_COMMANDS, scope=BotCommandScopeChat(42))
        self.assertEqual(self.bot.set_chat_menu_button.await_args.kwargs["chat_id"], 42)
        await self.enter()
        self.update.callback_query = None
        self.message.text = "/lock"
        with patch("bot.access.AccessGate", return_value=self.gate), self.assertRaises(ApplicationHandlerStop):
            await authorize(self.update, self.ctx)
        self.bot.delete_my_commands.assert_awaited_with(scope=BotCommandScopeChat(42))
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700)
        self.bot.unpin_all_chat_messages.assert_not_called()
        self.assertNotIn("read_panels", self.data)
        self.assertIsNone(self.gate.paired_user_id())
        await register_private(self.bot, self.gate)
        self.bot.set_my_commands.assert_awaited_once()

    async def test_pin_unique_protected_and_never_edited_into_transcript(self):
        await self.enter()
        self.bot.pin_chat_message.assert_awaited_once_with(chat_id=42, message_id=700, disable_notification=True)
        self.assertTrue(self.bot.send_message.await_args.kwargs["protect_content"])
        self.assertNotIn("Mensagem original", self.bot.send_message.await_args.kwargs["text"])
        self.assertIsNone(await self.click("pin:current", mid=700))
        self.assertIn("Mensagem original", self.message.reply_text.await_args.args[0])
        self.update.callback_query.edit_message_text.assert_not_awaited()
        self.bot.send_message.assert_awaited_once()
        await self.data["active_pin"].update(42, self.ctx.user_data["link"], "Outro título")
        self.bot.edit_message_text.assert_awaited_once()
        self.assertEqual(self.bot.edit_message_text.await_args.kwargs["message_id"], 700)
        self.assertIsNone(await self.click("pin:current", mid=701))
        self.assertTrue(self.update.callback_query.answer.await_args.kwargs["show_alert"])
        restored = ActivePin(self.bot, self.service)
        await restored.update(42)
        self.assertNotIn("Outro título", self.bot.edit_message_text.await_args.kwargs["text"])
        self.bot.send_message.assert_awaited_once()
        raw = next(self.root.glob("*.telegram.json")).read_text()
        for private in ("Original", "original", "Outro título", "Mensagem"):
            self.assertNotIn(private, raw)

    async def test_pin_recreated_only_when_missing_not_on_network_failure(self):
        pin = self.data["active_pin"]
        await pin.update(42, True, "Um")
        self.bot.edit_message_text.side_effect = NetworkError("timeout")
        await pin.update(42, True, "Dois")
        self.bot.send_message.assert_awaited_once()
        self.bot.edit_message_text.side_effect = BadRequest("Message to edit not found")
        self.bot.send_message.return_value = SimpleNamespace(message_id=701)
        await pin.update(42, True, "Dois")
        self.assertEqual(self.bot.send_message.await_count, 2)
        self.assertEqual(preferences(self.gate, 42, self.scope)["pin"], 701)

    def test_styles_use_utf16_and_preserve_untrusted_text(self):
        body, = body_pages([("Você", "  <b>& texto\n\nCodex\n**"), ("Codex", "**Resposta**")])
        self.assertIn("  <b>& texto\n\nCodex\n**", body.text)
        text = "💬 Projeto\n🟢 Disponível\n\n" + body.text
        result = styled(text, body=body)
        self.assertIsNone(result["parse_mode"])
        raw = text.encode("utf-16-le")
        labels = [raw[2*e.offset:2*(e.offset+e.length)].decode("utf-16-le") for e in result["entities"]
                  if e.type == MessageEntity.BOLD]
        self.assertEqual(labels, ["💬 Projeto", "🟢 Disponível", "👤 Você", "🤖 Codex", "Resposta"])

    def test_multi_page_code_keeps_all_characters_and_utf16_boundaries(self):
        code = "texto 😀 <a> & **literal**\n" * 250
        parts = list(body_pages([("Codex", "\x60\x60\x60txt\n" + code + "\x60\x60\x60\nFim")]))
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(p.text for p in parts), "🤖 Codex\n" + code + "Fim")
        formatted = []
        for part in parts:
            raw = part.text.encode("utf-16-le")
            self.assertLessEqual(len(raw), 6600)
            for kind, start, end in part.spans:
                if kind == MessageEntity.PRE:
                    formatted.append(raw[2*start:2*end].decode("utf-16-le"))
        self.assertEqual("".join(formatted), code)
