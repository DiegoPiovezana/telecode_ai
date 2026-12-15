"""Comandos privados e uma única mensagem de atalhos da conversa ativa."""

import asyncio
import logging
import time
import unicodedata

from telegram import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, MenuButtonCommands, MenuButtonDefault
from telegram.error import BadRequest, TelegramError

from bot.desktop_ui import quick_keys, styled
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, save_pin
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

logger = logging.getLogger(__name__)

DESKTOP_COMMANDS = [
    BotCommand("model", "🧠 Modelo e esforço da conversa"),
    BotCommand("menu", "🏠 Menu principal"),
    BotCommand("topicos", "🗂 Grupo privado e tópicos das conversas"),
    BotCommand("chats", "💬 Escolher uma conversa do PC"),
    BotCommand("refresh", "🔄 Atualizar a conversa e a disponibilidade"),
    BotCommand("status", "📨 Conversa ativa, envio e limites da conta"),
    BotCommand("accounts", "👤 Adicionar, nomear e escolher contas"),
    BotCommand("consumo", "📈 Histórico de tokens e gráficos de consumo"),
    BotCommand("usage", "📊 Limites, renovações e resets"),
    BotCommand("help", "❔ Como usar o bot"),
    BotCommand("id", "🪪 Consultar meu ID do Telegram"),
    BotCommand("lock", "🔐 Revogar meu acesso a este bot"),
    BotCommand("start", "Abrir o menu inicial"),
    BotCommand("history", "Último turno da conversa ativa"),
    BotCommand("quota", "Consultar o saldo das contas"),
]


async def register_private(bot, gate, commands=DESKTOP_COMMANDS):
    owner = gate.paired_user_id()
    try:
        # Versões antigas do modo isolado registravam o menu no escopo padrão.
        public = BotCommandScopeDefault()
        if await bot.get_my_commands(scope=public):
            await bot.delete_my_commands(scope=public)
        if not owner or gate.paired_user_id() != owner:
            return None
        scope = BotCommandScopeChat(owner)
        await bot.set_my_commands(commands, scope=scope)
        await bot.set_chat_menu_button(chat_id=owner, menu_button=MenuButtonCommands())
        if gate.paired_user_id() != owner:
            await bot.delete_my_commands(scope=scope)
            return None
        return owner
    except TelegramError as exc:
        logger.warning("Registro privado de comandos incompleto (%s)", type(exc).__name__)
        return None


def saved_pin(gate, owner):
    try:
        return preferences(gate, owner, scope_for(gate, owner))["pin"]
    except (OSError, DesktopError, ValueError, TypeError):
        return None


async def remove_private(bot, owner, message_id):
    if not owner:
        return
    try:
        await bot.delete_my_commands(scope=BotCommandScopeChat(owner))
        await bot.set_chat_menu_button(chat_id=owner, menu_button=MenuButtonDefault())
    except TelegramError as exc:
        logger.warning("Não foi possível retirar as sugestões (%s)", type(exc).__name__)
    if message_id:
        try:
            await bot.unpin_chat_message(chat_id=owner, message_id=message_id)
        except TelegramError as exc:
            logger.warning("Não foi possível desafixar o painel (%s)", type(exc).__name__)
        try:
            await bot.edit_message_text(chat_id=owner, message_id=message_id,
                                        text="🔐 Telecode AI · acesso revogado", reply_markup=None)
        except TelegramError as exc:
            logger.warning("Não foi possível retirar os atalhos (%s)", type(exc).__name__)


def _action(service, view, route, balances):
    if not view:
        return "💬 Escolher conversa", "chats"
    if service.outbox.pending(view.thread_id):
        return "📨 Acompanhar envio", "status"
    if hasattr(service, "route") and (not route or 0 in balances):
        return "👤 Escolher conta", "accounts"
    if view.availability == "busy":
        return "🔄 Conferir disponibilidade", "current"
    return "💬 Abrir conversa", "current"


def _percent(value):
    return "—" if value is None else f"{value:g}%".replace(".", ",")


def pin_text(name, balances):
    short, week = balances[:2]
    wait = balances[2] if len(balances) > 2 else "—"
    if week == 0:
        prefix = f"🔴 7d 0% · {wait}"
    elif short == 0 and week is not None:
        prefix = f"🟠 5h 0% · {wait}"
    else:
        icon = "⚪" if short is None or week is None else "🟢"
        prefix = f"{icon} {_percent(short)} / {_percent(week)}"
    prefix += " · "
    title = unicodedata.normalize("NFC", " ".join(name.split()))
    room = max(2, 32 - len(prefix))
    if len(title) > room:
        title = title[:room - 1].rstrip().rstrip("\u200d") + "…"
    return prefix + title


async def selected_limits(service, owner, scope, view, route):
    tag = route.tag if route else view.stamp[0]
    limits = {}
    rows = list_accounts(service.gate, owner, scope)
    if route and route not in service.routes(owner):
        return None
    await account_emails(service.gate, owner, scope, rows, {tag}, limits=limits,
                         active=view.stamp[0], desktop=service.connector)
    return limits.get(tag)


async def _balances(service, owner, scope, view, route):
    status = await selected_limits(service, owner, scope, view, route)
    return status.remaining if status else (None, None)


AUTO_INTERVAL = 30


def pin_target(context, owner):
    service = context.bot_data["desktop"]
    view = context.user_data.get("link")
    if not view or not context.bot_data.get("active_pin"):
        return None
    route = getattr(service, "route", None)
    return (scope_for(service.gate, owner), view.thread_id,
            route.tag if route else view.stamp[0],
            service.session if route else view.stamp[1])


async def refresh_pin(context, owner, *, target=None, balances=None, started=None, automatic=False):
    pin = context.bot_data.get("active_pin")
    view = context.user_data.get("link")
    title = context.user_data.get("active_name")
    if pin and view and title:
        if target is not None and pin_target(context, owner) != target:
            return
        return await pin.update(owner, view, title, target=target, balances=balances, started=started, automatic=automatic)


async def after_turn(context, owner, target, worker):
    """Esperar a tarefa já existente, sem consultar o histórico nem consumir o recibo."""
    if not target:
        return
    if worker:
        await asyncio.shield(worker)
    pin = context.bot_data["active_pin"]
    if pin_target(context, owner) != target:
        return
    started = time.monotonic()
    pin.pending_auto = started
    delay = pin.next_auto - started
    if delay > 0:
        await asyncio.sleep(delay)
    if pin.pending_auto == started:
        return await refresh_pin(context, owner, target=target, started=started, automatic=True)


class ActivePin:
    """O painel fixado nunca recebe mensagens do histórico, rascunhos ou confirmações."""

    def __init__(self, bot, service):
        self.bot, self.service = bot, service
        self.last = self.pinned = None
        self.lock = asyncio.Lock()
        self.pending_auto = None
        self.next_auto = 0
        self.latest = 0
        self.generation = 0

    def accepts(self, owner, message):
        mid = saved_pin(self.service.gate, owner)
        return bool(mid and message and message.chat_id == owner and message.message_id == mid)

    async def update(self, owner, view=None, name=None, *, target=None, balances=None,
                     started=None, automatic=False):
        # Uma consulta iniciada antes de outra atualização não deve sobrescrevê-la.
        started = time.monotonic() if started is None else started
        if started < self.latest:
            return
        self.generation += 1
        generation = self.generation
        async with self.lock:
            if generation != self.generation or started < self.latest:
                return
            if automatic:
                if time.monotonic() < self.next_auto:
                    return
                self.next_auto = time.monotonic() + AUTO_INTERVAL
            self.latest = started
            return await self._render(owner, view, name, target, balances, generation)

    async def _render(self, owner, view, name, target, supplied, generation):
        gate = self.service.gate
        try:
            scope = scope_for(gate, owner)
            settings = preferences(gate, owner, scope)
            mid = settings["pin"]
            if not view and not mid:
                return
            route = getattr(self.service, "route", None)
            balances = (None, None)
            if view:
                try:
                    if target and (scope != target[0] or view.thread_id != target[1]
                                   or (route.tag if route else view.stamp[0]) != target[2]
                                   or (self.service.session if route else view.stamp[1]) != target[3]):
                        return
                    if supplied is not None:
                        balances = supplied
                    else:
                        balances = await _balances(self.service, owner, scope, view, route)
                except (DesktopError, ValueError, OSError):
                    logger.info("Saldos do fixado indisponíveis.")
                verify_scope(gate, owner, scope)
                if generation != self.generation or route != getattr(self.service, "route", None):
                    return
                text = pin_text(name, balances)
                if getattr(view, "model_pair", None):
                    from core.prompt_usage import pin_detail
                    text += "\n" + pin_detail(self.service, owner, scope, view, route.tag if route else view.stamp[0])
            else:
                text = "Telecode AI"
            action = _action(self.service, view, route, balances)
            # Fixados anteriores à 1.5.1 eram sempre protegidos. Uma edição
            # não troca a proteção. Substituir apenas o atalho assinado deste bot.
            settings = preferences(gate, owner, scope)
            if settings["pin"] != mid:
                return
            copyable = settings.get("allow_copy", False)
            old = None
            if view and mid and settings.get("pin_copy", False) != copyable:
                old, mid = mid, None
            key = (scope, mid, text, action)
            options = dict(chat_id=owner, text=text, reply_markup=quick_keys([[action]], "pin"), **styled(text))
            if mid and key != self.last:
                try:
                    await self.bot.edit_message_text(message_id=mid, **options)
                except BadRequest as exc:
                    reason = str(exc).lower()
                    if "message to edit not found" in reason:
                        mid = None
                        save_pin(gate, owner, scope, None)
                    elif "message is not modified" not in reason:
                        raise
            if not mid and view:
                verify_scope(gate, owner, scope)
                message = await self.bot.send_message(**options, protect_content=not copyable, disable_notification=True)
                mid = message.message_id
                if old:
                    verify_scope(gate, owner, scope)
                    await self.bot.pin_chat_message(chat_id=owner, message_id=mid, disable_notification=True)
                    self.pinned = scope, mid
                save_pin(gate, owner, scope, mid, copyable=copyable)
                if old and old != mid:
                    verify_scope(gate, owner, scope)
                    await self.bot.unpin_chat_message(chat_id=owner, message_id=old)
            self.last = (scope, mid, text, action)
            if view and (scope, mid) != self.pinned:
                verify_scope(gate, owner, scope)
                await self.bot.pin_chat_message(chat_id=owner, message_id=mid, disable_notification=True)
                self.pinned = scope, mid
            return balances
        except (TelegramError, DesktopError, OSError, ValueError) as exc:
            logger.warning("Atalhos fixados indisponíveis (%s)", type(exc).__name__)
