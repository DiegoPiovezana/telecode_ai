"""Importação confirmada. Uma criação por vez na fila serial do bot."""
import asyncio
import logging
import secrets

from telegram.ext import ApplicationHandlerStop, TypeHandler

from bot.forum import STALE, title_hash
from bot.selection import snapshot
from bot.topic_sync import isolated, preview
from core.desktop_rpc import DesktopError
from core.telegram_settings import forums, preferences, copy_allowed

logger = logging.getLogger(__name__)


def excluded(group):
    return (set(group.get("uncertain", []))
            | {r.get("tid") for r in group.get("origins", {}).values() if r.get("tid")})


def linked(group):
    return {r["saved"]["thread_id"] for r in group["topics"].values()}


def conflict(group, digest):
    return any(r.get("digest") == digest for r in group.get("origins", {}).values())


async def plan(forum, owner, service, key):
    group = await forum.check(owner, key)
    if group.get("job") or group.get("plain") or not group.get("sync_account"):
        raise DesktopError("Confira a conta padrão e a importação em /topicos.")
    if snapshot(service, owner, forum.scope, None) != group["sync_account"]:
        raise DesktopError(STALE)
    rows, cursors, cursor = {}, set(), None
    while True:
        page, cursor = await service.topic_candidates(owner, cursor=cursor)
        for tid, title, _ in page:
            rows[tid] = title
        if not cursor:
            break
        if cursor in cursors:
            raise DesktopError("Paginação inválida. Nenhum tópico criado.")
        cursors.add(cursor)
    bound, pending = linked(group), excluded(group)
    missing = [(tid, title) for tid, title in rows.items() if tid not in bound and tid not in pending
               and not conflict(group, title_hash(title))]
    count = len(rows.keys() & bound)
    summary = (f"💬 Encontradas · {len(rows)}\n🔗 Já vinculadas · {count}\n"
               f"📥 Para importar · {len(missing)}\n⚠️ Para conferir · {len(rows) - count - len(missing)}")
    return missing, summary


def enqueue(forum, owner, key, proof, rows):
    current = forum.binding(owner, key)
    if (current.get("sync_account") != proof or not proof or current.get("job") or not rows
            or current.get("plain") or current.get("migration")
            or not preferences(forum.gate, owner, forum.scope).get("auto_restore", True)):
        raise DesktopError(STALE)
    queue = {tid: title_hash(name) for tid, name in rows}
    job = dict(token=secrets.token_hex(12), account=proof, queue=queue, total=len(queue),
               done=0, skipped=0, paused=False, mid=None)
    forum.save(owner, dict(current, job=job))
    return job


def progress(job):
    state = "⏸ Pausada" if job["paused"] else "📥 Em andamento" if job["queue"] else "✅ Concluída"
    return (f"{state} · {job['total'] - len(job['queue'])}/{job['total']}\n"
            f"Criados · {job['done']}  ·  Ignorados · {job['skipped']}")


def control(forum, owner, key, token, op):
    group = forum.binding(owner, key)
    job = group.get("job")
    if not job or job["token"] != token or group.get("migration") or op not in ("pause", "resume", "cancel", "skip"):
        raise DesktopError(STALE)
    if op == "cancel":
        forum.save(owner, dict(group, job=None))
        return "Importação cancelada. Os tópicos criados foram mantidos."
    if op == "skip":
        if not job["paused"]:
            raise DesktopError(STALE)
        queue = dict(job["queue"])
        del queue[next(iter(queue))]
        job = dict(job, queue=queue, skipped=job["skipped"] + 1)
        if not queue:
            forum.save(owner, dict(group, job=None))
            return progress(dict(job, paused=False))
    current = dict(job, paused=op == "pause", token=secrets.token_hex(12))
    forum.save(owner, dict(group, job=current))
    return progress(current)


async def report(forum, owner, job, detail=""):
    text = (f"🗂 {forum.group_name or 'Importação de tópicos'}\n\n{progress(job)}\n{detail}\n"
            + ("Gerencie em /topicos." if job["queue"] else "Confira os vínculos em /topicos."))
    try:
        if job["mid"]:
            await forum.bot.edit_message_text(chat_id=owner, message_id=job["mid"], text=text)
        else:
            msg = await forum.bot.send_message(chat_id=owner, text=text,
                                               protect_content=not copy_allowed(forum.gate, owner))
            job = dict(job, mid=msg.message_id)
    except Exception:
        logger.warning("Não foi possível atualizar o aviso de importação.")
    return job


async def step(forum, owner):
    group = forum.load(owner)
    job = group.get("job")
    if not job or job["paused"] or group.get("migration") or group.get("plain"):
        return
    key = group["key"]
    tid, digest = next(iter(job["queue"].items()))
    detail = ""
    try:
        group = await forum.check(owner, key)
        if job["account"] != group.get("sync_account"):
            raise DesktopError(STALE)
        if tid in linked(group) or tid in excluded(group) or conflict(group, digest):
            job = dict(job, skipped=job["skipped"] + 1)
        else:
            service = await isolated(forum, owner, job["account"])
            saved, title, context = (await preview(forum, owner, service, [tid]))[0]
            if title_hash(title) != digest:
                job = dict(job, skipped=job["skipped"] + 1)
                detail = "Título alterado. Revise a conversa em /topicos."
            else:
                result = await forum.link(owner, context, key, None, saved, title, None, service=service)
                job = dict(job, done=job["done"] + 1)
                if "⚠" in result:
                    detail = "Confira o fixado com /refresh no tópico."
        queue = dict(job["queue"])
        del queue[tid]
        job = dict(job, queue=queue)
    except Exception as exc:
        logger.warning("Importação pausada (%s)", type(exc).__name__)
        if not forum.group or forum.group.get("migration"):
            return
        # Sem repetição cega após erro. Se houve tentativa de criação, a reserva
        # assinada em Forum.link também bloqueia a repetição em um novo lote.
        detail = ("Confira o grupo antes de retomar. Se o tópico existir, use /vincular nele."
                  if tid in excluded(forum.group) else "Confira a conta e a conversa. Retome ou ignore o item em /topicos.")
        job = dict(job, paused=True)
    current = forum.binding(owner, key)
    if (current.get("job") or {}).get("token") != job["token"]:
        return
    forum.save(owner, dict(current, job=job if job["queue"] else None))
    updated = await report(forum, owner, job, detail)
    if updated != job and job["queue"]:
        forum.save(owner, dict(forum.binding(owner, key), job=updated))


class ImportTick:
    pass


def schedule_import(app, root):
    index = 0

    async def handle(item, context):
        nonlocal index
        try:
            owner = root.gate.paired_user_id()
            if owner and not root.desktop.running and not root.desktop.outbox.busy():
                root.load(owner)
                prefs = preferences(root.gate, owner, root.scope)
                active = [g for g in forums(prefs).values() if g.get("job") and not g["job"]["paused"]
                          and not g.get("migration")]
                if active and prefs.get("auto_restore", True):
                    group = active[index % len(active)]
                    index += 1
                    await step(root.target(owner, group["chat"]), owner)
        except Exception as exc:
            logger.warning("Ciclo de importação interrompido (%s)", type(exc).__name__)
        finally:
            if app.running:
                asyncio.get_running_loop().call_later(12, app.update_queue.put_nowait, ImportTick())
        raise ApplicationHandlerStop

    app.add_handler(TypeHandler(ImportTick, handle), group=-3)
    app.update_queue.put_nowait(ImportTick())
