"""Contas que o Telegram pode usar para executar conversas do projeto."""

import asyncio
import logging
import time

from bot.account_names import account_tools
from bot.desktop_ui import ACCOUNTS, HOME, PRIVACY, USAGE, NAV, account_status, edit, order_button, ordering, quick_keys
from bot.selection import forget_route, remember
from bot.private_menu import after_turn, pin_target, refresh_pin
from core.conversation_lock import ConversationBusy
from core.conversation_routes import verify_route
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.limit_display import order_key
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

logger = logging.getLogger(__name__)


def track(context, coroutine):
    tasks = context.bot_data.setdefault("reply_tasks", set())
    task = asyncio.create_task(coroutine)
    tasks.add(task)

    def finished(done):
        tasks.discard(done)
        if not done.cancelled() and (error := done.exception()):
            logger.warning("Operação de conversa encerrada (%s)", type(error).__name__)

    task.add_done_callback(finished)


async def show_routes(update, context, page, panel, *, permissions=False):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    rows = service.routes(owner)
    selected = service.route if service.route in rows else None
    scope = scope_for(service.gate, owner)
    priority = ordering(context.bot_data, scope)
    limits = {}
    if not permissions and rows:
        emails = await account_emails(service.gate, owner, scope, list_accounts(service.gate, owner, scope),
                                      {row.tag for row in rows}, limits=limits)
        if rows != service.routes(owner):
            raise DesktopError("A lista de contas mudou. Abra /accounts novamente.")
        rows = sorted(rows, key=lambda row: order_key(row.name, limits.get(row.tag), priority))
    last = max(0, (len(rows) - 1) // 6)
    page = min(page or 0, last)
    visible = rows[page * 6:page * 6 + 6]
    lines = ["🔐 Permissões do projeto" if permissions else "👤 Minhas contas",
             "📁 " + service.project.name[:60], "",
             "Confirme as alterações no PC." if permissions else (
                 f"✅ Envio pelo Telegram · {selected.title}" if selected else "Escolha uma conta para enviar mensagens.")]
    if not permissions:
        lines.append("⚡ Prioridade de uso" if priority else "🔤 Ordem por apelido")
    buttons = []
    for row in visible:
        lines.extend(["", ("✅ " if selected == row else "🔹 ") + row.title])
        if not permissions:
            lines.append("📧 " + emails.get(row.tag, "E-mail indisponível"))
            lines.append(account_status(limits.get(row.tag)))
        lines.append("Conversas e limites" if row.granted else "Só limites · requer autorização no PC")
        if permissions:
            verb = "Revogar" if row.granted else "Autorizar"
            buttons.append((f"{verb} {row.name} · {workspace_label(row.kind)}", ("permission", row, not row.granted)))
        elif row.granted:
            if selected != row:
                buttons.append((f"Usar {row.name} · {workspace_label(row.kind)}", ("choose", row)))
        else:
            buttons.append((f"Autorizar {row.name} no PC", ("permission", row, True)))
    action = "permissions" if permissions else "accounts"
    if page:
        buttons.append(("Anteriores", (action, page - 1)))
    if page < last:
        buttons.append(("Próximas", (action, page + 1)))
    if permissions:
        return await panel(update, context, "\n".join(lines), buttons + [PRIVACY, ACCOUNTS, HOME])
    if rows:
        lines.append("\nO envio pode compartilhar o contexto original com o espaço escolhido. "
                     "A conta do Desktop continua a mesma.")
    else:
        lines.append("\nToque em Adicionar conta e conclua o login no PC.")
    previous = context.user_data.get("link")
    if previous and selected:
        buttons.append(("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    buttons.extend(account_tools(service, owner))
    if rows:
        label, key = order_button(priority, "accounts")
        buttons.append((label, NAV[key]))
        buttons.append(("🔐 Permissões do projeto", ("permissions", 0)))
    buttons.extend([("🔄 Atualizar contas", ("accounts",)), USAGE, HOME])
    await panel(update, context, "\n".join(lines), buttons)


async def permission_prompt(service, owner, row, grant, message):
    try:
        await service.permission(owner, row, grant)
        if not grant:
            forget_route(service, owner, row)
        text = ("Conversas autorizadas. Use /accounts e escolha a conta."
                if grant else "Autorização retirada. Os limites continuam disponíveis.")
    except Exception as exc:
        text = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a permissão no PC."
    verify_scope(service.gate, owner, row.scope)
    await edit(message, "🔐 Permissões do projeto\n\n" + text,
               reply_markup=quick_keys([[("👤 Contas", "accounts"), ("🏠 Menu", "home")]]))


async def handle_route(update, context, action, args, panel):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    row = args[0]
    previous = context.user_data.get("link")
    name = context.user_data.get("active_name")
    context.user_data.clear()
    if previous:
        context.user_data["link"] = previous
        context.user_data["selected"] = previous.thread_id
        context.user_data["active_name"] = name
    if action == "permission":
        verify_route(service.gate, owner, service.project, row, require_grant=False)
        now = time.monotonic()
        if now - context.bot_data.get("permission_time", -30) < 30:
            raise DesktopError("Aguarde 30 segundos antes de solicitar outra autorização.")
        context.bot_data["permission_time"] = now
        message = await panel(update, context, f"🔐 Confirme no PC\n\n👤 {row.title}\n📁 {service.project.name[:60]}\n\n"
                              "Confira a conta e o projeto em até 90 segundos.")
        track(context, permission_prompt(service, owner, row, args[1], message))
        return
    await service.choose(owner, row)
    remember(context, owner)
    await refresh_pin(context, owner)
    buttons = [("Conversas", ("list", None)), ACCOUNTS, HOME]
    if previous:
        buttons.insert(0, ("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    step = ("Toque em Verificar conversa original para voltar à conversa e conferir a disponibilidade."
            if previous else "Toque em Conversas e escolha a que deseja continuar.")
    await panel(update, context, f"✅ Conta de envio selecionada\n\n👤 {row.title}\n📁 {service.project.name[:60]}\n\n"
                f"{step}\nDesktop e VS Code podem ficar abertos em outras conversas.", buttons)


async def send_selected(service, owner, row, revision, text, message, automatic, receive, on_busy, context):
    try:
        verify_route(service.gate, owner, service.project, row)
        if service.route != row:
            raise DesktopError("Conta alterada. Verifique /accounts.")
        target = pin_target(context, owner)
        client_id = await service.send(owner, revision, text)
    except Exception as exc:
        verify_scope(service.gate, owner, row.scope)
        if isinstance(exc, ConversationBusy):
            return await on_busy(str(exc))
        error = str(exc) if isinstance(exc, DesktopError) else "Confira /status antes de repetir."
        await edit(message, "⚠️ Envio não concluído\n\n" + error)
        return
    verify_scope(service.gate, owner, row.scope)
    running = service.running
    worker = running[1] if running and running[0].client_id == client_id else None
    try:
        await edit(message, f"⏳ Pedido iniciado\n\n👤 {row.title}\n\n"
                   "Aguarde a conclusão para retomar esta conversa no PC. Use /status para acompanhar.")
        if automatic:
            await receive(service, owner, revision.thread_id, client_id, message)
    finally:
        if target and not asyncio.current_task().cancelling():
            await after_turn(context, owner, target, worker)
