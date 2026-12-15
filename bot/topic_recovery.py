"""Tópicos sem acesso ao executor até o conector confirmar a cadeia original."""
import asyncio
import hashlib
import secrets
import time
from dataclasses import replace
from types import SimpleNamespace

from telegram.error import BadRequest

from bot.desktop_ui import quick_keys, styled
from bot.forum import STALE, title_forum
from bot.selection import snapshot
from bot.topic_sync import isolated
from core.conversation_rpc import history_stamp
from core.desktop import revision
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences, forums

LOCKED = "🔒 Histórico pendente · envio bloqueado"
FAILED = "O Codex ainda não confirmou o histórico original. O envio continua bloqueado."
NOTICE = LOCKED + "\n\nUse Recuperar histórico quando a conversa original estiver acessível no Codex."


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def head(service, rpc, account, tid):
    await service._visible(rpc, tid)
    thread, turn, _ = await service._read(rpc, tid, full=False)
    if (thread.get("archived") or thread.get("attachedToThreadId") or not thread.get("name")
            or not thread.get("sessionId") or not thread.get("modelProvider")
            or not turn.get("id") or turn.get("itemsView") != "notLoaded"):
        raise DesktopError(FAILED)
    view = replace(revision(thread, turn, account), method=None, availability="unknown")
    return thread, view, dict(turn=digest(turn["id"]), fork=digest(thread.get("forkedFromId") or ""))


async def metadata(forum, owner, service, tid):
    async with service._connection(owner) as (rpc, account):
        thread, view, marker = await head(service, rpc, account, tid)
    context = SimpleNamespace(user_data=dict(link=view, selected=tid))
    return forum.selection(owner, context, service), title_forum(thread["name"]), context, marker


def binding(forum, owner, key, topic, version):
    row = forum.binding(owner, key, topic, version)
    current = forums(preferences(forum.gate, owner, forum.scope)).get(forum.chat)
    if (not current or current["key"] != key or current.get("migration") or current.get("plain")
            or current["topics"].get(str(topic)) != row or not row.get("recovery")):
        raise DesktopError(STALE)
    return row


async def pin(forum, owner, key, topic, version):
    await forum.check(owner, key)
    row = binding(forum, owner, key, topic, version)
    mid = row["pin"]
    if not mid:
        markup = quick_keys([[("🔄 Recuperar histórico", "recover:" + version)]], "topic")
        msg = await forum.bot.send_message(chat_id=forum.chat, message_thread_id=topic, text=NOTICE,
                    protect_content=True, disable_notification=True, reply_markup=markup, **styled(NOTICE))
        if msg.chat_id != forum.chat or msg.message_thread_id != topic:
            raise DesktopError(STALE)
        mid = msg.message_id
        row = binding(forum, owner, key, topic, version)
        group = forum.group
        forum.save(owner, dict(group, topics={**group["topics"], str(topic):dict(row, pin=mid)}))
    await forum.check(owner, key)
    binding(forum, owner, key, topic, version)
    try:
        await forum.bot.pin_chat_message(chat_id=forum.chat, message_id=mid, disable_notification=True)
    except BadRequest as exc:
        if "message to pin not found" not in str(exc).lower():
            raise
        row = binding(forum, owner, key, topic, version)
        group = forum.group
        forum.save(owner, dict(group, topics={**group["topics"], str(topic):dict(row, pin=None)}))
        raise DesktopError("Use /refresh no tópico para recriar o fixado.") from None


async def chain(rpc, tid, mode):
    # Comparar a sequência inteira, sem reter textos ou confiar só no turno mais novo.
    cursor, seen, turns = None, set(), {}
    while True:
        params = dict(threadId=tid, sortDirection="desc", limit=4 if mode == "full" else 50, itemsView=mode)
        if cursor:
            params["cursor"] = cursor
        page = await rpc.call("thread/turns/list", params)
        if not page.get("data") or "nextCursor" not in page:
            raise DesktopError(FAILED)
        for item in page["data"]:
            uid = item.get("id")
            if (not uid or uid in turns or item.get("itemsView") != mode
                    or mode == "full" and not isinstance(item.get("items"), list)):
                raise DesktopError(FAILED)
            turns[uid] = item.get("status")
        cursor = page["nextCursor"]
        if cursor is None:
            return list(turns.items())
        if not cursor or cursor in seen:
            raise DesktopError(FAILED)
        seen.add(cursor)


async def verify(service, owner, scope, saved, marker):
    tid = saved["thread_id"]
    async with service._connection(owner) as (rpc, account):
        thread, first, anchor = await head(service, rpc, account, tid)
        if snapshot(service, owner, scope, first) != saved or marker["fork"] != anchor["fork"]:
            raise DesktopError(STALE)
        stamp = history_stamp(thread)
        ids = await chain(rpc, tid, "notLoaded")
        if (ids[0][0] != first.turn_id or not any(digest(uid) == marker["turn"] for uid, _ in ids)
                or ids != await chain(rpc, tid, "full")):
            raise DesktopError(FAILED)
        end, last, _ = await head(service, rpc, account, tid)
        if last != first or history_stamp(end) != stamp:
            raise DesktopError(STALE)
    view, name, _, _ = await service.history(owner, tid, structured=True, previous=first)
    if (snapshot(service, owner, scope, view) != saved or replace(view, method=None) != first
            or view.availability != "available" or view.method != "turn/start"):
        raise DesktopError("Confira a disponibilidade da conversa no PC.")
    return view, name


async def recover(forum, owner, key, topic, version):
    await forum.check(owner, key)
    row = binding(forum, owner, key, topic, version)
    saved = row["saved"]
    if forum.desktop.running or forum.desktop.outbox.busy():
        raise DesktopError("Aguarde o envio atual.")
    try:
        async with asyncio.timeout(90):
            service = await isolated(forum, owner, dict(saved, thread_id=None, tree=None))
            view, name = await verify(service, owner, forum.scope, saved, row["recovery"])
    except (DesktopError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        return FAILED
    group = await forum.check(owner, key)
    if (binding(forum, owner, key, topic, version) != row or service.running or service.outbox.busy()
            or snapshot(service, owner, forum.scope, view) != saved):
        raise DesktopError(STALE)
    current = dict(row, version=secrets.token_hex(12))
    del current["recovery"]
    forum.save(owner, dict(group, topics={**group["topics"], str(topic):current}))
    session = forum.session(owner, forum.group, topic)
    session.use(service.route, service.session, view, name)
    try:
        await session.pin(force=True)
    except Exception:
        return "Histórico confirmado. Use /refresh para atualizar o fixado."
    return "✅ Histórico original confirmado. Confira o fixado antes de enviar."


async def handle(forum, owner, group, topic, query, message, command):
    row = group["topics"][str(topic)]
    args = forum, owner, group["key"], topic, row["version"]
    if query:
        if query.data != "topic:recover:" + row["version"] or message.message_id != row["pin"]:
            return await query.answer("Botão expirado. Use /refresh.")
        now = time.monotonic()
        if now < forum.recovery_due.get(topic, 0):
            return await query.answer("Aguarde um minuto entre tentativas.")
        forum.recovery_due[topic] = now + 60
        await query.answer("Conferindo o histórico original…")
        text = await recover(*args)
    else:
        if command == "/refresh" or not row["pin"]:
            await pin(*args)
            if command == "/refresh":
                return
        text = NOTICE + "\nNenhuma mensagem foi enviada ao Codex."
    current = await forum.check(owner, group["key"])
    if current["topics"].get(str(topic), {}).get("saved") != row["saved"]:
        raise DesktopError(STALE)
    await forum.bot.send_message(chat_id=forum.chat, message_thread_id=topic, text=text,
                                 protect_content=True, **styled(text))
