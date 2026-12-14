"""Contas que o Telegram pode usar para executar conversas do projeto."""

import asyncio
import logging
import time

from core.conversation_lock import ConversationBusy
from core.conversation_routes import verify_route
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.usage_profiles import verify_scope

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


async def show_routes(update, context, page, panel):
    service = context.bot_data["desktop"]
    rows = service.routes(update.effective_user.id)
    selected = service.route if service.route in rows else None
    last = max(0, (len(rows) - 1) // 6)
    if page is None:
        page = rows.index(selected) // 6 if selected else 0
    page = min(page, last)
    title = "Contas para conversas · " + service.project.name[:60]
    lines = [title, "✅ indica a conta escolhida no Telegram." if selected
             else "Selecione uma conta para enviar. A leitura local continua disponível.", ""]
    buttons = []
    for row in rows[page * 6:page * 6 + 6]:
        lines.append(("✅ " if selected == row else "") + row.title
                     + (" · Só limites" if not row.granted else ""))
        if row.granted:
            if selected != row:
                buttons.append((f"Usar Conta {row.number} · {workspace_label(row.kind)}", ("choose", row)))
            buttons.append((f"Revogar conversas da Conta {row.number} no PC", ("permission", row, False)))
        else:
            buttons.append((f"Autorizar Conta {row.number} no PC", ("permission", row, True)))
    if page:
        buttons.append(("Anteriores", ("accounts", page - 1)))
    if page < last:
        buttons.append(("Mais contas", ("accounts", page + 1)))
    lines.append("\nPara cadastrar outro login, abra /usage. A escolha aqui preserva o login do Desktop.")
    lines.append("Cada envio pode compartilhar o contexto original com o espaço escolhido.")
    if not rows:
        lines.append("Nenhum perfil conectado. Toque em Uso e limites e adicione uma conta no PC.")
    previous = context.user_data.get("link")
    if previous and selected:
        buttons.append(("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    buttons.extend([("Atualizar contas", ("accounts",)), ("Uso e limites", ("usage",)),
                    ("Conversas", ("list", None))])
    await panel(update, context, "\n".join(lines), buttons)


async def permission_prompt(service, owner, row, grant, message):
    try:
        await service.permission(owner, row, grant)
        text = ("Conversas autorizadas. Use /accounts e escolha a conta."
                if grant else "Autorização retirada. Os limites continuam disponíveis.")
    except Exception as exc:
        text = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a permissão no PC."
    verify_scope(service.gate, owner, row.scope)
    await message.edit_text(text, parse_mode=None)


async def handle_route(update, context, action, args, panel):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    row = args[0]
    previous = context.user_data.get("link")
    context.user_data.clear()
    if previous:
        context.user_data["link"] = previous
        context.user_data["selected"] = previous.thread_id
    if action == "permission":
        verify_route(service.gate, owner, service.project, row, require_grant=False)
        now = time.monotonic()
        if now - context.bot_data.get("permission_time", -30) < 30:
            raise DesktopError("Aguarde 30 segundos antes de solicitar outra autorização.")
        context.bot_data["permission_time"] = now
        await panel(update, context, f"{row.title}\nConfira a conta e o projeto no PC em até 90 segundos.")
        track(context, permission_prompt(service, owner, row, args[1], update.callback_query.message))
        return
    await service.choose(owner, row)
    buttons = [("Conversas", ("list", None)), ("Contas", ("accounts",))]
    if previous:
        buttons.insert(0, ("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
    step = ("Toque em Verificar conversa original para voltar à conversa e conferir a disponibilidade."
            if previous else "Toque em Conversas e escolha a que deseja continuar.")
    await panel(update, context, f"✅ {row.title}\nSelecionada no Telegram para {service.project.name[:60]}.\n"
                f"{step}\nDesktop e VS Code podem ficar abertos em outras conversas.", buttons)


async def send_selected(service, owner, row, revision, text, message, automatic, receive, on_busy):
    try:
        verify_route(service.gate, owner, service.project, row)
        if service.route != row:
            raise DesktopError("Conta alterada. Verifique /accounts.")
        client_id = await service.send(owner, revision, text)
    except Exception as exc:
        verify_scope(service.gate, owner, row.scope)
        if isinstance(exc, ConversationBusy):
            return await on_busy(str(exc))
        error = str(exc) if isinstance(exc, DesktopError) else "Confira /status antes de repetir."
        await message.edit_text(error, parse_mode=None)
        return
    verify_scope(service.gate, owner, row.scope)
    await message.edit_text(f"{row.title}\nPedido iniciado. Aguarde a conclusão para retomar esta conversa no PC. "
                            "Use /status para acompanhar.", parse_mode=None)
    if automatic:
        await receive(service, owner, revision.thread_id, client_id, message)
