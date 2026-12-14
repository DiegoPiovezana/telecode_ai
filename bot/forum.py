"""Fórum pessoal no modo Desktop. Cadastro e mudanças de vínculo somente no privado."""

import asyncio
import logging
import secrets
import time
import unicodedata

from telegram.ext import ApplicationHandlerStop

from bot.desktop_panels import panel
from bot.desktop_ui import CHATS, HOME, styled
from bot.selection import account_proof, snapshot
from bot.topic import Topic
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, save_forum
from core.usage_profiles import confirm_at_pc, scope_for, verify_scope

logger = logging.getLogger(__name__)
TOPICS = ("🗂 Tópicos", ("topics",))
SETUP = ("Crie um supergrupo privado com tópicos, sem canal vinculado e só com você e o bot. "
         "Você deve ser o dono. Dê ao bot as permissões de gerenciar tópicos e fixar mensagens. "
         "Envie /vincular no Geral e confirme no privado e no PC.\n\n"
         "Não compartilhe convites. Quem entrar poderá ver mensagens anteriores.")
STALE = "Vínculo alterado. Abra /topicos no privado."
UNSAFE = "Grupo não autorizado ou permissões insuficientes. Confira /topicos no privado."


def title_forum(name):
    text = " ".join(check_visible(name).split())
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cc", "Cf") or c == "\u200d")
    return text.encode("utf-16-le")[:256].decode("utf-16-le", "ignore").rstrip() or "Conversa"


async def inspect_group(bot, owner, chat):
    info, member, admin, count = await asyncio.gather(
        bot.get_chat(chat), bot.get_chat_member(chat, owner),
        bot.get_chat_member(chat, bot.id), bot.get_chat_member_count(chat))
    if (info.id != chat or chat >= 0 or info.type != "supergroup" or not info.is_forum
            or info.username or info.active_usernames or info.linked_chat_id or info.location
            or member.user.id != owner or member.status != "creator"
            or admin.user.id != bot.id or admin.status != "administrator"
            or not admin.can_manage_topics or not admin.can_pin_messages or count != 2):
        raise DesktopError(UNSAFE)
    return title_forum(info.title)


class Forum:
    """Cada instância pertence a um único projeto e a um único pareamento por vez."""

    def __init__(self, bot, desktop):
        self.bot, self.desktop = bot, desktop
        self.gate = desktop.gate
        self.scope = self.group = self.request = None
        self.sessions = {}
        self.prompt_at = self.last_notice = -100

    def reset(self):
        self.group = self.scope = self.request = None
        for session in self.sessions.values():
            session.clear()
        self.sessions.clear()

    def load(self, owner):
        scope = scope_for(self.gate, owner)
        settings = preferences(self.gate, owner, scope)
        saved = settings.get("forum")
        if saved and saved["project"] != project_key(self.desktop.project):
            raise DesktopError("O grupo pertence a outro projeto. Desvincule no projeto de origem.")
        if self.scope != scope:
            self.reset()
            self.scope, self.group = scope, saved
        if (saved or {}).get("key") != (self.group or {}).get("key"):
            raise DesktopError(STALE)
        if saved and (saved["chat"] != self.group["chat"] or saved["project"] != self.group["project"]):
            raise DesktopError(STALE)
        return self.group

    def save(self, owner, group):
        verify_scope(self.gate, owner, self.scope)
        save_forum(self.gate, owner, self.scope, group)
        self.group = group

    def remove(self, owner):
        for session in self.sessions.values():
            session.clear()
        self.sessions.clear()
        self.request = None
        self.group = None
        self.save(owner, None)

    def binding(self, owner, key, topic=None, version=None):
        group = self.load(owner)
        if not group or group["key"] != key:
            raise DesktopError(STALE)
        if topic is None:
            return group
        row = group["topics"].get(str(topic))
        if not row or row["version"] != version:
            raise DesktopError(STALE)
        return row

    async def check(self, owner, key):
        group = self.binding(owner, key)
        try:
            await inspect_group(self.bot, owner, group["chat"])
        except DesktopError:
            if self.group and self.group["key"] == key:
                self.remove(owner)
            raise
        return self.binding(owner, key)

    async def private(self, owner, text):
        verify_scope(self.gate, owner, self.scope)
        await self.bot.send_message(chat_id=owner, text=text, protect_content=True, **styled(text))

    async def request_link(self, owner, chat, topic):
        group = self.load(owner)
        if self.request and time.monotonic() - self.request[0] < 5:
            return
        if group and group["chat"] != chat:
            return
        try:
            name = await inspect_group(self.bot, owner, chat)
        except DesktopError:
            if group:
                self.remove(owner)
            raise
        if group and not topic:
            return await self.private(owner, "🗂 Grupo já autorizado\n\nUse /topicos para gerenciar conversas.")
        if not group:
            topic = None
        self.request = (time.monotonic(), chat, topic, name, secrets.token_hex(8))
        await self.private(owner, f"🗂 Pedido de vínculo · {name}\n\nAbra /topicos em até 5 minutos para conferir.")

    async def authorize_group(self, owner, request):
        if self.load(owner) or not request or request != self.request or time.monotonic() - request[0] > 300:
            raise DesktopError(STALE)
        self.request = None
        _, chat, _, name, _ = request
        if time.monotonic() - self.prompt_at < 30:
            raise DesktopError("Aguarde 30 segundos antes de pedir outra confirmação.")
        self.prompt_at = time.monotonic()
        if await inspect_group(self.bot, owner, chat) != name:
            raise DesktopError(STALE)
        notice = (f"Autorizar o fórum privado do Telecode AI?\n\nGrupo · {name}\nID · {chat}\n"
                  f"Projeto · {self.desktop.project}\n\nOs tópicos escolhidos poderão receber títulos, "
                  "saldos e conversas. Não adicione outras pessoas nem compartilhe convites.")
        if not await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Autorizar grupo privado"):
            raise DesktopError("Grupo não autorizado no PC.")
        if await inspect_group(self.bot, owner, chat) != name:
            raise DesktopError(STALE)
        self.save(owner, dict(chat=chat, key=secrets.token_hex(12), project=project_key(self.desktop.project), topics={}))

    def session(self, owner, group, topic):
        row = group["topics"][str(topic)]
        if topic not in self.sessions or self.sessions[topic].version != row["version"]:
            if topic in self.sessions:
                self.sessions[topic].clear()
            self.sessions[topic] = Topic(self, owner, group, topic, row)
        return self.sessions[topic]

    def selection(self, owner, context):
        view = context.user_data.get("link")
        route = self.desktop.route
        if (not route or not view or view.thread_id != context.user_data.get("selected")
                or view.stamp != (route.tag, self.desktop.session) or not view.session or not view.provider):
            raise DesktopError("Escolha a conta em /accounts e abra a conversa em /chats antes de vincular.")
        return snapshot(self.desktop, owner, self.scope, view)

    async def link(self, owner, context, key, topic, expected, title, version):
        group = await self.check(owner, key)
        if self.selection(owner, context) != expected or self.desktop.outbox.busy() or self.desktop.running:
            raise DesktopError("Seleção alterada ou envio pendente. Confira /status.")
        view, name, _, _ = await self.desktop.history(owner, expected["thread_id"], structured=True)
        if (title_forum(name) != title or snapshot(self.desktop, owner, self.scope, view) != expected):
            raise DesktopError(STALE)
        topics = group["topics"]
        old = topics.get(str(topic))
        if (old or {}).get("version") != version:
            raise DesktopError(STALE)
        if old and any(old["saved"][k] != expected[k] for k in ("tree", "thread_id")):
            raise DesktopError("Este tópico pertence a outra conversa.")
        if any(v["saved"]["thread_id"] == view.thread_id and k != str(topic) for k, v in topics.items()):
            raise DesktopError("Conversa já vinculada. Abra /topicos.")
        if not old and len(topics) >= 32:
            raise DesktopError("Limite de 32 tópicos por grupo. Desvincule um tópico antes de continuar.")
        await self.check(owner, key)
        if not topic:
            created = await self.bot.create_forum_topic(chat_id=group["chat"], name=title)
            topic = created.message_thread_id
            if type(topic) is not int or topic <= 1 or str(topic) in topics:
                raise DesktopError(STALE)
        group = self.binding(owner, key)
        topics = group["topics"]
        old = topics.get(str(topic))
        if (old or {}).get("version") != version:
            raise DesktopError(STALE)
        row = dict(version=secrets.token_hex(12), saved=expected, pin=old["pin"] if old else None)
        self.save(owner, dict(group, topics={**topics, str(topic): row}))
        session = self.session(owner, self.group, topic)
        session.use(self.desktop.route, self.desktop.session, view, name)
        self.request = None
        try:
            await session.pin(force=True)
        except Exception as exc:
            logger.warning("Fixação de tópico pendente (%s)", type(exc).__name__)
            self.binding(owner, key, topic, row["version"])
            return "⚠️ Tópico vinculado. Use /refresh nele para tentar fixar novamente."
        return f"✅ Tópico {topic} vinculado · {title}\nAbra o fixado no grupo para continuar."

    async def menu(self, update, context, action="topics", *args):
        owner = update.effective_user.id
        group = self.load(owner)
        context.user_data.pop("target", None)
        notice = ""
        request = self.request
        if request and time.monotonic() - request[0] > 300:
            self.request = request = None
        if action == "topics_approve":
            await panel(update, context, "🔐 Confirme o grupo no PC em até 90 segundos.")
            await self.authorize_group(owner, *args)
            group, request = self.group, None
        if not group:
            buttons = []
            if request:
                buttons.append(("🔐 Autorizar no PC", ("topics_approve", request)))
                notice = f"📨 {request[3]} · ID {request[1]}\n\n"
            return await panel(update, context, "🗂 Grupo privado\n\n" + notice + SETUP, buttons + [HOME])
        key = group["key"]
        if action == "topics_remove":
            self.binding(owner, *args)
            dest = "grupo e todos os vínculos" if len(args) == 1 else f"tópico {args[1]}"
            return await panel(update, context,
                               f"🔓 Desvincular {dest}?\n\nAs mensagens e os fixados já publicados permanecem no Telegram.",
                               [("Desvincular", ("topics_drop", *args)), TOPICS])
        if action == "topics_drop":
            self.binding(owner, *args)
            if len(args) == 1:
                self.remove(owner)
                return await panel(update, context, "✅ Grupo desvinculado.", [HOME])
            topic = args[1]
            if topic in self.sessions:
                self.sessions.pop(topic).clear()
            topics = dict(group["topics"])
            del topics[str(topic)]
            self.save(owner, dict(group, topics=topics))
            group = self.group
            notice = "✅ Tópico desvinculado."
        if action == "topics_preview":
            self.binding(owner, args[0])
            expected = self.selection(owner, context)
            topic = args[1]
            old = group["topics"].get(str(topic))
            if topic and not old and (not request or request[2] != topic or request[4] != args[2]):
                raise DesktopError(STALE)
            if old and (old["version"] != args[2] or old["saved"]["thread_id"] != expected["thread_id"]):
                raise DesktopError(STALE)
            title = title_forum(context.user_data["active_name"])
            verb = "Criar tópico" if not topic else f"Vincular ao tópico {topic}"
            await self.check(owner, key)
            return await panel(update, context,
                f"🗂 {verb}?\n\n💬 {title}\n👤 {self.desktop.route.title}\nGrupo · {group['chat']}\n\n"
                "O título e os saldos ficarão visíveis no grupo. O histórico será aberto sob demanda. "
                "Cada envio pede confirmação e pode compartilhar o contexto original com esta conta.",
                [(verb, ("topics_link", key, topic, expected, title, (old or {}).get("version"))), TOPICS])
        if action == "topics_link":
            notice = await self.link(owner, context, *args)
            group, request = self.group, None
        lines = ["🗂 Tópicos do projeto", f"Grupo · {group['chat']} · {len(group['topics'])} tópicos", "",
                 "Para criar ou trocar a conta, escolha /accounts e abra a conversa em /chats. "
                 "Para usar um tópico existente, envie /vincular dentro dele. A conta de cada tópico fica fixa."]
        if notice:
            lines += ["", notice]
        buttons = []
        tid = context.user_data.get("selected")
        found = False
        labels = {account_proof(self.desktop, owner, self.scope, r): r.title
                  for r in self.desktop.routes(owner) if r.granted}
        for number, row in group["topics"].items():
            saved = row["saved"]
            topic = int(number)
            session = self.sessions.get(topic)
            name = session.name if session else None
            label = name or "Conversa " + saved["thread_id"][:8]
            if tid == saved["thread_id"]:
                found = True
                label = context.user_data.get("active_name") or label
                buttons.append(("👤 Atualizar conta do tópico " + number, ("topics_preview", key, topic, row["version"])))
            account = labels.get(saved["account"], "Revogada")
            lines.append(f"• {number} · {label[:20]} · {account[:24]}")
            buttons.append((f"❌ Desvincular {number} · {label[:24]}", ("topics_remove", key, topic, row["version"])))
        if tid and not found:
            if request and request[2] and str(request[2]) not in group["topics"]:
                buttons.insert(0, (f"🔗 Vincular ao tópico {request[2]}", ("topics_preview", key, request[2], request[4])))
            buttons.insert(0, ("➕ Criar tópico da conversa", ("topics_preview", key, None, None)))
        buttons += [CHATS, ("🔓 Desvincular grupo", ("topics_remove", key)), HOME]
        await panel(update, context, "\n".join(lines), buttons)

    async def refresh_usage(self, owner, scope, balances, started):
        if self.scope != scope:
            return
        for session in list(self.sessions.values()):
            route = session.service.route
            if route and route.tag in balances and session.view:
                try:
                    await session.pin(balances[route.tag], started=started)
                except Exception as exc:
                    logger.warning("Fixado do tópico indisponível (%s)", type(exc).__name__)

    async def handle(self, update, context, owner, chat):
        group = self.load(owner)
        if group and group["chat"] != chat:
            return
        message = update.effective_message
        change = update.chat_member or update.my_chat_member
        if change or (update.message and (message.new_chat_members or message.left_chat_member)):
            if self.request and self.request[1] == chat:
                self.request = None
            if group:
                joined = message and any(m.id not in (owner, self.bot.id) for m in message.new_chat_members)
                if (joined or (message and message.left_chat_member)
                        or (change and (change.new_chat_member.user.id not in (owner, self.bot.id)
                                        or change.new_chat_member.status in ("left", "kicked")))):
                    self.remove(owner)
                    return await self.private(owner, "🔒 Grupo desvinculado por mudança de participantes. Confira /topicos.")
                await self.check(owner, group["key"])
            return
        user = update.effective_user
        query = update.callback_query
        if (not user or user.is_bot or user.id != owner or not message or message.chat_id != chat
                or not (update.message or query) or message.sender_chat or message.via_bot
                or message.forward_origin or message.is_automatic_forward):
            return
        if query and (not message.from_user or message.from_user.id != self.bot.id):
            return
        if not query and (not message.text or message.date.timestamp() <= context.bot_data.get("ready_at", 0)):
            return
        topic = message.message_thread_id if message.is_topic_message else None
        command = (message.text or "").strip().lower()
        if not query and command.startswith("/"):
            command, _, username = command.partition("@")
            if username and username != self.bot.username.lower():
                return
            if command == "/vincular":
                return await self.request_link(owner, chat, topic if topic and topic > 1 else None)
            if command not in ("/refresh", "/history", "/status"):
                return
        if not group or not topic or topic <= 1 or str(topic) not in group["topics"]:
            return
        await self.check(owner, group["key"])
        await self.session(owner, group, topic).handle(context, message, query, command)

    async def intercept(self, update, context):
        """Nenhum evento de grupo pode chegar aos handlers de administração."""
        chat = update.effective_chat
        if not chat or chat.type == "private":
            return
        try:
            owner = self.gate.paired_user_id()
            if owner and chat.type == "supergroup":
                try:
                    await self.handle(update, context, owner, chat.id)
                except Exception as exc:
                    logger.warning("Operação de tópico recusada (%s)", type(exc).__name__)
                    user = update.effective_user
                    notify = (user and owner == user.id) or update.chat_member or update.my_chat_member
                    if notify and time.monotonic() - self.last_notice > 10:
                        self.last_notice = time.monotonic()
                        detail = str(exc) if isinstance(exc, DesktopError) else "Verifique o grupo e suas permissões."
                        await self.private(owner, f"⚠️ Tópicos\n\n{detail}\nConfira /topicos e /status antes de repetir.")
        except Exception as exc:
            logger.warning("Acesso ao fórum indisponível (%s)", type(exc).__name__)
        raise ApplicationHandlerStop
