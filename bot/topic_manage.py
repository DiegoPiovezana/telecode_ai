"""Configuração e importação no privado do proprietário."""
from bot.desktop_panels import panel
from bot.forum import STALE, TOPICS, title_forum
from bot.selection import snapshot
from bot.topic_import import control, enqueue, plan, progress
from bot.topic_sync import MODES, configure, isolated
from core.desktop_rpc import DesktopError
from core.telegram_settings import preferences


async def manage(forum, update, context, action, key, *args):
    owner = update.effective_user.id
    group = await forum.check(owner, key)
    if group.get("plain") or not preferences(forum.gate, owner, forum.scope).get("auto_restore", True):
        raise DesktopError("Use um grupo com tópicos e ative a retomada em Permissões.")
    target = f"🗂 {forum.group_name}\n📁 {forum.desktop.project.name}"
    proof = group.get("sync_account")
    job = group.get("job")

    async def show(text, buttons=()):
        return await panel(update, context, target + "\n\n" + text, [*buttons, TOPICS])

    if action == "topics_setup_account":
        offset, = args
        routes = [r for r in forum.desktop.routes(owner) if r.granted]
        buttons = [(r.title, ("topics_setup_choose", key, r)) for r in routes[offset:offset+8]]
        if offset:
            buttons.append(("⬅️ Anteriores", (action, key, offset-8)))
        if len(routes) > offset+8:
            buttons.append(("➡️ Próximas", (action, key, offset+8)))
        if proof:
            buttons.append(("Remover padrão e voltar ao manual", ("topics_setup_clear", key, proof)))
        return await show("👤 Escolha a conta padrão para novos tópicos." if routes else
                          "Autorize uma conta em /accounts.", buttons)
    if action == "topics_setup_clear":
        if job or args[0] != proof:
            raise DesktopError("Confira a importação e a conta padrão.")
        forum.offers.clear()
        forum.save(owner, dict(group, sync_account=None, reverse="manual", sync="manual", suggestions={}))
        return await show("Conta padrão removida. Os tópicos mantiveram as contas anteriores.")
    if action in ("topics_setup_choose", "topics_setup_save"):
        route = args[0]
        service = forum.desktop.topic_session(None)
        await service.choose(owner, route)
        selected = snapshot(service, owner, forum.scope, None)
        if action == "topics_setup_choose":
            return await show(f"👤 {route.title}\n\nUsar esta conta nos dois sentidos e nas importações? "
                              "Os tópicos existentes manterão suas contas. As sugestões pendentes serão encerradas.",
                              [("✅ Usar como padrão", ("topics_setup_save", key, route, selected, proof))])
        if args[1:] != (selected, proof):
            raise DesktopError(STALE)
        configure(forum, owner, key, group.get("sync", "assist"), service)
        return await show("✅ Conta padrão · " + route.title)
    if action == "topics_setup_reverse":
        return await show("📲 Telegram → Codex\n\nAssistida · pede confirmação no privado.\n"
                          "Automática · cria a conversa vazia ao abrir um tópico.\nManual · use /vincular.",
                          [(label, ("topics_setup_preview", key, mode)) for mode, label in MODES.items()])
    if action == "topics_setup_preview" and args[0] == "manual":
        forum.offers.clear()
        forum.save(owner, dict(group, reverse="manual"))
        return await show("Telegram → Codex · Manual")
    if action == "topics_import_control":
        return await show(control(forum, owner, key, *args))
    if action == "topics_import" and job:
        if not job["queue"] and job.get("pending"):
            return await show(progress(job), [
                ("🔄 Tentar novamente apenas as pendentes", ("topics_import_control", key, job["token"], "retry")),
                ("Encerrar lote", ("topics_import_control", key, job["token"], "cancel"))])
        buttons = [("▶️ Retomar" if job["paused"] else "⏸ Pausar",
                    ("topics_import_control", key, job["token"], "resume" if job["paused"] else "pause"))]
        if job["paused"]:
            buttons.append(("⏭ Ignorar este item", ("topics_import_control", key, job["token"], "skip")))
        buttons.append(("Cancelar importação", ("topics_import_control", key, job["token"], "cancel")))
        return await show(progress(job), buttons)
    if not proof:
        return await show("Escolha primeiro a conta padrão do grupo.",
                          [("👤 Conta padrão do grupo", ("topics_setup_account", key, 0))])
    service = await isolated(forum, owner, proof)
    target += "\n👤 " + service.route.title
    if action == "topics_setup_preview":
        return await show("Telegram → Codex · " + MODES[args[0]] +
                          "\n\nO título será salvo no Codex local. A primeira mensagem ainda pede confirmação.",
                          [("Confirmar", ("topics_setup_enable", key, proof, args[0]))])
    if action == "topics_setup_enable" and proof == args[0] and args[1] in MODES:
        forum.offers.clear()
        forum.save(owner, dict(group, reverse=args[1]))
        return await show("✅ Telegram → Codex · " + MODES[args[1]])
    if action == "topics_import":
        rows, summary = await plan(forum, owner, service, key)
        offset = 0
    elif action == "topics_import_review" and args[0] == proof:
        rows, summary, offset = args[1:]
    elif action == "topics_import_start" and args[0] == proof:
        job = enqueue(forum, owner, key, proof, args[1])
        return await show(progress(job) + "\n\nPara pausar ou cancelar, abra /topicos.")
    else:
        raise DesktopError(STALE)
    buttons = []
    preview = ""
    if rows:
        preview = "\n\n" + "\n".join(f"• {title_forum(t)[:55]} · {tid[-8:]}" for tid, t in rows[offset:offset+8])
        for label, pos in (("⬅️ Anteriores", offset-8), ("➡️ Próximas", offset+8)):
            if 0 <= pos < len(rows):
                buttons.append((label, ("topics_import_review", key, proof, rows, summary, pos)))
        buttons.append((f"📥 Importar todas ({len(rows)})", ("topics_import_start", key, proof, rows)))
        preview += "\n\nOs títulos e limites ficarão visíveis no grupo. Nenhum turno será enviado."
    return await show(summary + preview, buttons)
