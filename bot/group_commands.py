"""Sugestões exclusivas do proprietário e troca privada da conta de um único vínculo."""
import asyncio
import logging
import time
from types import SimpleNamespace

from telegram import BotCommand, BotCommandScopeChatMember, InlineKeyboardButton, InlineKeyboardMarkup

from bot.conversation_accounts import PRIORITY_INFO, PRIORITY_OFF, PRIORITY_ON, ranked_granted
from bot.desktop_panels import panel
from bot.desktop_ui import HOME, send_panel
from bot.selection import account_proof, snapshot
from core.desktop_rpc import DesktopError
from core.telegram_settings import copy_allowed
from core.usage_profiles import verify_scope

logger = logging.getLogger(__name__)
COMMANDS = (
    BotCommand("acompanhar", "🔔 Avisar quando a conversa ficar livre"),
    BotCommand("cancelar_aviso", "🔕 Parar de acompanhar esta conversa"),
    BotCommand("liberar", "🔓 Liberar envio da conversa no PC"),
    BotCommand("refresh", "🔄 Atualizar conversa e fixado"),
    BotCommand("history", "💬 Consultar histórico"),
    BotCommand("status", "📊 Verificar conversa e envio"),
    BotCommand("model", "🧠 Modelo e esforço deste tópico"),
    BotCommand("usage", "🔋 Limites da conta vinculada"),
    BotCommand("account", "👤 Ver conta e trocar no privado"),
    BotCommand("vincular", "🔗 Solicitar vínculo no privado"),
    BotCommand("help", "❓ Ajuda do grupo"),
)
HELP = ("🗂 Comandos do grupo\n\n" + "\n\n".join(f"/{c.command} · {c.description}" for c in COMMANDS)
        + "\n\nUse os comandos na conversa vinculada. No Geral, use /vincular para iniciar o cadastro. "
          "Gerencie contas e permissões no privado.")
STALE = "Vínculo alterado. Use /account novamente na conversa de origem."


def registered_chats(gate, owner):
    from core.telegram_settings import preferences, forums
    from core.usage_profiles import scope_for
    try:
        return tuple(forums(preferences(gate, owner, scope_for(gate, owner))))
    except Exception:
        return ()  # Uma preferência ilegível nunca impede a revogação local.


async def unregister(bot, owner, chat):
    try:
        async with asyncio.timeout(5):
            await bot.delete_my_commands(scope=BotCommandScopeChatMember(chat, owner))
    except Exception as exc:
        logger.warning("Remoção de sugestões pendente (%s)", type(exc).__name__)


async def register(forum, owner, group):
    # O chamador acabou de validar grupo, administrador e proprietário.
    key = (owner, forum.scope, group["chat"], group["key"])
    now = time.monotonic()
    if forum.menu_key == key and now < forum.menu_due:
        return
    forum.menu_key, forum.menu_due = key, now + 90
    try:
        verify_scope(forum.gate, owner, forum.scope)
        async with asyncio.timeout(5):
            await forum.bot.set_my_commands(COMMANDS, scope=BotCommandScopeChatMember(group["chat"], owner))
        forum.menu_due = now + 86400
    except Exception as exc:
        logger.warning("Registro das sugestões pendente (%s)", type(exc).__name__)


def labels(forum, owner):
    return {account_proof(forum.desktop, owner, forum.scope, route): route
            for route in forum.desktop.routes(owner) if route.granted}


async def account(topic):
    forum, owner = topic.forum, topic.owner
    route = labels(forum, owner).get(topic.saved["account"])
    name = route.title if route else "Conta indisponível"
    group = await forum.check(owner, topic.key)
    row = forum.binding(owner, topic.key, topic.topic, topic.version)
    if forum.desktop.exclusive(owner, topic.tid):
        return await forum.bot.send_message(chat_id=topic.chat, message_thread_id=topic.destination,
                                            protect_content=forum.protect(owner),
                                            text=f"👤 {name}\n\n🔒 Conversa exclusiva\nEsta conta é fixa, mesmo sem saldo.")
    if row.get("priority"):
        name += "\n⚡ Prioridade automática"
    code = f"ga:{topic.chat}:{topic.topic}:{topic.version}"
    button = InlineKeyboardButton("👤 Escolher conta", callback_data=code)
    where = "" if group.get("plain") else f"💬 {forum.topic_name(topic.topic) or 'Tópico vinculado'}\n"
    text = (f"👤 {name}\n📁 {forum.desktop.project.name}\n\n{where}🗂 {forum.group_name}\n\n"
            "A troca vale só para esta conversa.")
    await send_panel(forum.bot, text, chat_id=owner, protect_content=not copy_allowed(forum.gate, owner),
                     reply_markup=InlineKeyboardMarkup([[button]]))
    await forum.check(owner, topic.key)
    forum.binding(owner, topic.key, topic.topic, topic.version)
    await forum.bot.send_message(chat_id=topic.chat, message_thread_id=topic.destination, protect_content=forum.protect(owner),
                                 text=f"👤 {name}\n\nEnviei a opção de troca no privado.")


async def choose(update, context, chat, topic, version, page=0, route=None, confirmed=None):
    from bot.forum import title_forum
    owner = update.effective_user.id
    context.user_data.pop("target", None)
    forum = context.bot_data["forum"].target(owner, chat)
    group = forum.load(owner)
    if not group or group["chat"] != chat:
        raise DesktopError(STALE)
    key = group["key"]
    await forum.check(owner, key)
    row = forum.binding(owner, key, topic, version)
    if row.get("recovery"):
        raise DesktopError("Recupere o histórico antes de trocar a conta.")
    old = row["saved"]
    if forum.desktop.exclusive(owner, old["thread_id"]):
        raise DesktopError("🔒 Conversa exclusiva. A conta não pode ser alterada.")
    routes = labels(forum, owner)
    current = routes.get(old["account"])
    available = [r for r in routes.values() if r != current]
    heading = (f"📁 {forum.desktop.project.name} · 🗂 {forum.group_name}" +
               ("" if group.get("plain") else f"\n💬 {forum.topic_name(topic) or 'Tópico vinculado'}") +
               "\n👤 Atual · " + (current.title if current else "Indisponível"))

    def action(*args):
        return ("group_account", chat, topic, version, *args)

    if route is None:
        ordered = await ranked_granted(context, forum, owner)
        forum.binding(owner, key, topic, version)
        available = [r for r in ordered if r != current]
        buttons = [(r.title, action(page, r)) for r in available[page*6:page*6+6]]
        if current and not row.get("native_topic"):
            buttons.insert(0, (PRIORITY_OFF if row.get("priority") else PRIORITY_ON,
                               action(page, "priority")))
        if page:
            buttons.append(("Anteriores", action(page-1)))
        if (page+1)*6 < len(available):
            buttons.append(("Próximas", action(page+1)))
        hint = "⚡ Contas por prioridade de uso" if available else "Nenhuma outra conta autorizada neste projeto."
        if row.get("priority"):
            hint += "\nEscolher uma conta desativa a prioridade automática."
        if row.get("native_topic"):
            hint += "\n🔒 A recuperação exige a sessão original. Prioridade automática indisponível."
        return await panel(update, context, heading + "\n\n" + hint, buttons + [HOME])
    if route == "priority":
        if not current or row.get("native_topic"):
            raise DesktopError(STALE)
        enabled = not row.get("priority")
        if enabled and confirmed is None:
            return await panel(update, context, heading + "\n\n" + PRIORITY_INFO,
                               [("✅ Ativar nesta conversa", action(page, route, True)), HOME])
        if enabled and confirmed is not True:
            raise DesktopError(STALE)
        forum.set_priority(owner, key, topic, version, enabled)
        text = ("⚡ Prioridade automática ativa. A conta será conferida antes do próximo envio."
                if enabled else "📌 Esta conversa usará a conta atual.")
        return await panel(update, context, heading + "\n\n" + text, [HOME])
    if route not in available or available[available.index(route)].title != route.title:
        raise DesktopError(STALE)
    service = forum.desktop.topic_session(None)
    service.topic_origin = group["topics"][str(topic)].get("origin")
    await service.choose(owner, route)
    view, title, _, _ = await service.history(owner, old["thread_id"], structured=True)
    saved = snapshot(service, owner, forum.scope, view)
    if any(saved[k] != old[k] for k in ("tree", "thread_id")):
        raise DesktopError("Não foi possível confirmar o histórico original. Conta mantida.")
    title = title_forum(title)
    if confirmed is None:
        return await panel(update, context, heading + f"\n💬 {title}\n\nTrocar para {route.title}?\n"
                           "O próximo envio confirmado poderá compartilhar o histórico original com essa conta. "
                           "O privado e as outras conversas ficam como estão.",
                           [("✅ Confirmar troca", action(page, route, (saved, title))), ("Cancelar", ("home",))])
    if confirmed != (saved, title):
        raise DesktopError(STALE)
    selection = SimpleNamespace(user_data=dict(link=view, selected=view.thread_id))
    result = await forum.link(owner, selection, key, topic, saved, title, version, service=service)
    return await panel(update, context, f"👤 {route.title}\n{result}", [HOME])
