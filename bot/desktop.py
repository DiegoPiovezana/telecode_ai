"""Interface do histórico do PC, sem os comandos do perfil isolado."""

import asyncio
import logging
import secrets
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, TypeHandler, filters

from bot.access import authorize
from bot.conversation_accounts import handle_route, send_selected, show_routes, track
from bot.conversation_release import handle_release
from core.account_desktop import AccountDesktop
from bot.desktop_usage import usage_command
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.usage_profiles import list_accounts, scope_for

logger = logging.getLogger(__name__)
PAGE_TTL = 600
ACCOUNTS_PER_PAGE = 10


def chunks(text, limit=3300):
    """O Telegram conta unidades UTF-16. Não cortar emojis, descartar espaços ou resumir."""
    start = size = 0
    for index, char in enumerate(text):
        units = 2 if ord(char) > 0xFFFF else 1
        if size + units > limit:
            yield text[start:index]
            start, size = index, 0
        size += units
    yield text[start:]


async def panel(update, context, text, buttons=()):
    # Referências opacas, ligadas ao painel atual. Cursores e texto não vão no callback.
    nonce = secrets.token_urlsafe(9)
    rows = [[InlineKeyboardButton(label, callback_data=f"pc:{nonce}:{i}")]
            for i, (label, _) in enumerate(buttons)]
    context.user_data["panel"] = (nonce, time.monotonic(), [value for _, value in buttons])
    options = dict(reply_markup=InlineKeyboardMarkup(rows) if rows else None,
                   parse_mode=None, disable_web_page_preview=True)
    if update.callback_query:
        await update.callback_query.edit_message_text(text, **options)
    else:
        await update.effective_message.reply_text(text, protect_content=True, **options)


async def show_chats(update, context, cursor=None):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    chats, older = await service.chats(update.effective_user.id, cursor)
    context.user_data.clear()
    buttons = [(name[:60], ("read", tid, None, 0)) for tid, name in chats]
    if older:
        buttons.append(("Mais conversas", ("list", older)))
    if cursor:
        buttons.append(("Início", ("list", None)))
    buttons.extend([("Contas", ("accounts",)), ("Uso e limites", ("usage",))])
    text = ("Conversas do PC\nAbra uma conversa para consultar as mensagens originais."
            if chats else "Nenhuma conversa disponível neste projeto.")
    await panel(update, context, text, buttons)


async def show_history(update, context, tid, cursor=None, index=0, previous=None):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    link = context.user_data.get("link")
    if previous is None and link and link.thread_id == tid:
        previous = link
    revision, name, content, older = await service.history(
        update.effective_user.id, tid, cursor, previous=previous)
    context.user_data.clear()
    context.user_data["link"] = revision
    pages = list(chunks(content))
    index = min(index, len(pages) - 1)
    context.user_data["selected"] = tid
    receipt = service.outbox.pending(tid)
    account_mode = isinstance(service, AccountDesktop)
    choose_account = account_mode and not service.route
    label = f"Conta {revision.number} · {workspace_label(revision.workspace_type)}"
    title = f"{label} · {name[:70]}"
    mode = "Somente leitura"
    buttons = []
    if account_mode:
        role = "Leitura" if choose_account else "Envio"
        title = f"{name[:70]}\n{role} · {label}"
    if receipt:
        mode = "Há um envio em acompanhamento. Use /status."
    elif cursor:
        mode = "Histórico · volte ao turno mais recente para continuar."
    elif account_mode:
        if revision.availability == "busy":
            mode = "🔒 Em uso no PC\nConclua o trabalho no PC e toque em Atualizar disponibilidade."
            if (revision.writer_locked and revision.status[1] == "completed"
                    and not service.running and not service.outbox.busy()):
                mode = "🔒 Em uso no PC\nO último turno terminou. Toque em Liberar conversa do PC para conferir a trava."
                buttons.append(("🔓 Liberar conversa do PC", ("free_pc", revision)))
        elif revision.availability != "available":
            mode = "⚪ Disponibilidade não confirmada\nConfira a conversa no PC e use /refresh."
        elif choose_account:
            mode = "🟢 Disponível\nPara continuar, toque em Escolher conta de envio."
        elif revision.method == "turn/start":
            mode = "🟢 Disponível\nDigite sua mensagem aqui. Você poderá revisá-la antes de enviar."
            context.user_data["target"] = (revision, name, time.monotonic())
        if choose_account and revision.availability == "available":
            buttons.append(("Escolher conta de envio", ("accounts",)))
    elif service.allow_input and revision.method:
        context.user_data["target"] = (revision, name, time.monotonic())
        mode = "Envie texto para revisar antes de confirmar na fila do Codex."
    elif service.allow_input:
        mode = "Entrada indisponível. Confira o estado da conversa no PC."
    if receipt:
        buttons.append(("Consultar envio", ("status", tid)))
    if index:
        buttons.append(("Parte anterior", ("read", tid, cursor, index - 1)))
    if index + 1 < len(pages):
        buttons.append(("Próxima parte", ("read", tid, cursor, index + 1)))
    if older:
        buttons.append(("Turno anterior", ("read", tid, older, 0)))
    refresh = "Atualizar disponibilidade" if account_mode and not cursor else "Atualizar e ir ao mais recente"
    buttons.extend([(refresh, ("read", tid, None, 0)), ("Conversas", ("list", None))])
    if not choose_account:
        buttons.append(("Contas", ("accounts",)))
    elif revision.availability != "available":
        buttons.append(("Escolher conta de envio", ("accounts",)))
    await panel(update, context, f"{title}\n{mode}\nParte {index + 1}/{len(pages)}\n\n{pages[index]}", buttons)


async def show_accounts(update, context, page=None):
    service = context.bot_data["desktop"]
    context.user_data.pop("target", None)
    if isinstance(service, AccountDesktop):
        return await show_routes(update, context, page, panel)
    account = await service.accounts(update.effective_user.id)
    number = account.number
    # Os espaços só de limites não recebem um número de autorização de conversas.
    owner = update.effective_user.id
    extra = []
    try:
        scope = scope_for(service.gate, owner)
        extra = [(row.label, row.kind) for row in list_accounts(service.gate, owner, scope)
                 if row.number is None]
    except (DesktopError, OSError, ValueError, TypeError):
        pass  # Preservar o menu de conversas se o cadastro de limites estiver indisponível.
    count = len(account.tags)
    last = (count + len(extra) - 1) // ACCOUNTS_PER_PAGE
    if page is None:
        page = ((number or 1) - 1) // ACCOUNTS_PER_PAGE
    page = min(page, last)
    start = page * ACCOUNTS_PER_PAGE
    visible = (account.entries + tuple(extra))[start:start + ACCOUNTS_PER_PAGE]
    lines = [f"Contas autorizadas · {count} para conversas", f"Só limites · {len(extra)}" if extra else ""]
    buttons = []
    for index, (label, category) in enumerate(visible, start=start + 1):
        title = f"Conta {index}" if index <= count else "Só limites"
        row = f"{title} · {label or 'E-mail indisponível'} · {workspace_label(category)}"
        lines.append(f"✅ {row} · Ativa no servidor local" if index == number else row)
    if last:
        lines.append(f"\nPágina {page + 1} de {last + 1}")
        if page:
            buttons.append(("Contas anteriores", ("accounts", page - 1)))
        if page < last:
            buttons.append(("Mais contas", ("accounts", page + 1)))
    lines.append("")
    if number:
        if number <= start or number > start + len(visible):
            lines.append(f"A Conta {number} está ativa no servidor local.")
        if service.selected == account.stamp:
            lines.append(f"O bot está usando a Conta {number}.")
            previous = context.user_data.get("link")
            if previous:
                buttons.append(("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
        else:
            lines.append(f"Confirme a Conta {number} para usá-la no Telegram.")
            buttons.append((f"Confirmar Conta {number}", ("select", account)))
    else:
        lines.append("A conta ativa no servidor local ainda não está autorizada. Use registrar_conta.cmd no PC.")
    if any(label is None or category is None for label, category in visible[:max(0, count - start)]):
        lines.append("Para atualizar um cadastro antigo, selecione o espaço no PC e execute registrar_conta.cmd.")
    lines.append("\nO servidor de conversas pode usar uma conta diferente da janela do Codex.")
    lines.append("Para adicionar uma conta só para limites, abra /usage.")
    lines.append("Para trocar, conclua os envios pendentes, selecione a conta no PC e toque em Verificar conta.")
    buttons.extend([("Verificar conta", ("accounts",)), ("Conversas", ("list", None)),
                    ("Uso e limites", ("usage",))])
    await panel(update, context, "\n".join(lines), buttons)


STATUS = {
    "none": "Nenhum envio pendente para esta conversa.",
    "queued": "Na fila original. Se a conversa estiver fechada, abra-a no PC.",
    "running": "O Codex está respondendo.",
    "unknown": "Ainda não foi possível localizar o envio. Confira o PC antes de repetir.",
    "uncertain": "O histórico indica interrupção. Confira o PC, pois o turno pode estar em execução.",
    "completed": "Resposta recebida. Use /refresh para abrir o turno completo.",
    "interrupted": "Turno interrompido. Confira o PC.",
    "failed": "O turno falhou. Confira o PC antes de tentar de novo.",
}


async def show_status(update, context, tid):
    state, answer = await context.bot_data["desktop"].status(update.effective_user.id, tid)
    context.user_data.pop("target", None)
    buttons = [("Abrir conversa", ("read", tid, None, 0))]
    if state in ("unknown", "uncertain"):
        pending = context.bot_data["desktop"].outbox.pending(tid)
        if pending:
            buttons.append(("Revisar recibo local", ("review", tid, pending.client_id)))
    if state in ("queued", "running", "uncertain", "unknown"):
        buttons.insert(0, ("Consultar envio", ("status", tid)))
    await panel(update, context, result_text(state, answer), buttons)


def result_text(state, answer):
    if not answer:
        return STATUS[state]
    parts = list(chunks(answer))
    suffix = "\n\nUse /refresh para ler as demais partes." if len(parts) > 1 else ""
    return "Codex\n\n" + parts[0] + suffix


async def receive_reply(service, user_id, tid, client_id, message):
    """Uma resposta, apenas para o envio confirmado no chat privado. Nunca varrer outras conversas."""
    try:
        async with asyncio.timeout(150):
            while True:
                await asyncio.sleep(5)
                state, answer = await service.status(user_id, tid, client_id)
                if state == "none":
                    return
                if state in ("completed", "failed", "interrupted"):
                    if service.gate.paired_user_id() == user_id:
                        await message.edit_text(result_text(state, answer), parse_mode=None,
                                                disable_web_page_preview=True)
                    return
    except TimeoutError:
        return  # /status pode ser consultado depois. Não repetir a escrita.
    except Exception as exc:
        logger.warning("Recebimento interrompido (%s)", type(exc).__name__)


async def dispatch(update, context):
    query = update.callback_query
    user_id = update.effective_user.id
    if query:
        panel_state = context.user_data.get("panel")
        parts = query.data.split(":")
        if (not panel_state or len(parts) != 3 or parts[1] != panel_state[0]
                or time.monotonic() - panel_state[1] > PAGE_TTL
                or not parts[2].isascii() or not parts[2].isdigit() or int(parts[2]) >= len(panel_state[2])):
            await query.answer("Painel expirado. Use /chats.", show_alert=True)
            return
        context.user_data.pop("panel", None)
        action, *args = panel_state[2][int(parts[2])]
        await query.answer()
        if action == "list":
            return await show_chats(update, context, *args)
        if action == "read":
            return await show_history(update, context, *args)
        if action in ("free_pc", "confirm_pc", "check_pc", "assist_pc", "restore_pc"):
            return await handle_release(update, context, action, args, panel)
        if action == "accounts":
            return await show_accounts(update, context, *args)
        if action == "usage":
            return await usage_command(update, context)
        if action in ("permission", "choose"):
            return await handle_route(update, context, action, args, panel)
        if action == "select":
            number = await context.bot_data["desktop"].select(user_id, args[0])
            previous = context.user_data.get("link")
            context.user_data.clear()
            buttons = [("Conversas", ("list", None))]
            if previous:
                buttons.insert(0, ("Verificar conversa original", ("read", previous.thread_id, None, 0, previous)))
            kind = workspace_label(args[0].workspace_type)
            return await panel(update, context, f"Conta {number} selecionada · {kind}\n"
                               "O histórico só será aberto se o Codex permitir.", buttons)
        if action == "review":
            return await panel(update, context,
                "Confira no PC se o envio saiu da fila e se a execução acabou. "
                "Encerrar o recibo libera novos envios e não altera a conversa. "
                "Repetir o mesmo pedido pode duplicar o trabalho.",
                [("Voltar", ("status", args[0])), ("Conferi no PC, encerrar recibo", ("release", *args))])
        if action == "release":
            await context.bot_data["desktop"].acknowledge(user_id, *args)
            return await panel(update, context, "Recibo local encerrado. Nenhum pedido reenviado.",
                               [("Atualizar", ("read", args[0], None, 0))])
        if action == "status":
            return await show_status(update, context, *args)
        if action in ("send", "send_reply"):
            # Descartar a confirmação antes do primeiro I/O mutável. Não repetir em caso de dúvida.
            revision, text = args
            context.user_data.clear()
            context.user_data["selected"] = revision.thread_id
            context.user_data["link"] = revision
            service = context.bot_data["desktop"]
            if isinstance(service, AccountDesktop):
                row = service.route
                if not row or revision.method != "turn/start" or row.tag != revision.stamp[0]:
                    raise DesktopError("Conta alterada. Abra /accounts.")
                await panel(update, context, f"Verificando a conversa e a autorização de {row.title}…\n"
                            "A primeira verificação do Codex pode levar até 2 min 30 s.")
                checking = context.user_data["panel"]

                async def on_busy(notice):
                    # Uma resposta tardia não deve invalidar um painel mais recente.
                    if context.user_data.get("panel") is not checking:
                        return await query.message.edit_text(notice, parse_mode=None)
                    await panel(update, context, notice, [
                        ("Atualizar conversa", ("read", revision.thread_id, None, 0, revision)),
                        ("Escolher outra conversa", ("list", None)),
                    ])

                track(context, send_selected(service, user_id, row, revision, text, query.message,
                                             action == "send_reply", receive_reply, on_busy))
                return
            client_id = await service.send(user_id, revision, text)
            notice = "Mensagem aceita na fila da conversa original. Use /status ou /refresh para consultar."
            if action == "send_reply":
                notice += "\nAguardando esta resposta por até 2 min 30 s."
            await panel(update, context, notice, [("Consultar envio", ("status", revision.thread_id))])
            if action == "send_reply":
                tasks = context.bot_data.setdefault("reply_tasks", set())
                task = asyncio.create_task(receive_reply(service, user_id, revision.thread_id, client_id, query.message))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            return
        return

    text = update.message.text or ""
    cmd = text.split(maxsplit=1)[0].split("@")[0].lower() if text.strip() else ""
    if cmd == "/accounts":
        return await show_accounts(update, context)
    if cmd == "/help":
        return await update.effective_message.reply_text(
            "Desktop · comandos privados\n/chats · conversas originais\n/refresh · último turno\n"
            "🔓 Liberar conversa do PC · acompanha a liberação de uma conversa bloqueada\n"
            "/status · envio confirmado\n/accounts · escolher a conta de conversas\n"
            "/usage · limites e cadastro de contas no PC\n/lock · revogar o pareamento",
            protect_content=True)
    if cmd in ("/start", "/chats"):
        return await show_chats(update, context)
    tid = context.user_data.get("selected")
    if cmd == "/status" and tid:
        return await show_status(update, context, tid)
    if cmd in ("/refresh", "/history") and tid:
        return await show_history(update, context, tid)
    if cmd.startswith("/") or not text.strip():
        return await panel(update, context, "Use /chats para escolher uma conversa ou /refresh para atualizar.")
    target = context.user_data.pop("target", None)
    if not target or time.monotonic() - target[2] > PAGE_TTL:
        service = context.bot_data["desktop"]
        if isinstance(service, AccountDesktop) and tid:
            if not service.route:
                return await panel(update, context, "Nada enviado. Escolha a conta para continuar esta conversa.",
                                   [("Escolher conta de envio", ("accounts",))])
            return await panel(update, context, "Nada enviado. Atualize a conversa antes de digitar de novo.",
                               [("Atualizar disponibilidade", ("read", tid, None, 0))])
        return await panel(update, context, "Nada enviado. Atualize com /refresh. Se estiver em leitura, use o acesso remoto oficial do Codex.")
    revision, name, _ = target
    service = context.bot_data["desktop"]
    if isinstance(service, AccountDesktop):
        row = service.route
        if not row or revision.stamp != (row.tag, service.session):
            raise DesktopError("A seleção mudou. Reabra a conversa.")
        return await panel(update, context,
            f"Enviar com {row.title}?\nProjeto · {service.project.name[:60]}\nConversa · {name[:70]}\n\n"
            "O contexto original poderá ser compartilhado com esta conta e espaço. "
            "Confira o texto acima. Deixe esta conversa livre no PC até a resposta. "
            "Desktop e VS Code podem continuar abertos em outras conversas.",
            [("Enviar e receber esta resposta", ("send_reply", revision, text)),
             ("Enviar e consultar manualmente", ("send", revision, text)),
             ("Cancelar", ("read", revision.thread_id, None, 0))])
    await panel(update, context,
                f"Enviar à Conta {revision.number} · {workspace_label(revision.workspace_type)} · {name[:70]}?\n"
                "O Codex usará o histórico original quando a conversa estiver livre ou for reaberta no PC. "
                "Confira o texto acima e mantenha esta conta ativa até a conclusão.",
                [("Enviar e receber esta resposta", ("send_reply", revision, text)),
                 ("Enviar e consultar manualmente", ("send", revision, text)),
                 ("Cancelar", ("read", tid, None, 0))])


async def safe_dispatch(update, context):
    try:
        await dispatch(update, context)
    except Exception as exc:
        context.user_data.pop("target", None)
        context.user_data.pop("panel", None)
        logger.warning("Operação do Desktop não concluída (%s)", type(exc).__name__)
        notice = str(exc) if isinstance(exc, DesktopError) else "Não foi possível confirmar a operação local."
        await update.effective_message.reply_text(
            notice + "\nUse /status antes de repetir, /accounts para conferir o login ou /chats para recarregar.",
            protect_content=True)


def build_desktop_application(token, desktop):
    # Atualizações em série evitam que dois toques consumam a mesma confirmação.
    app = Application.builder().token(token).concurrent_updates(False).build()
    app.bot_data["desktop"] = desktop
    app.add_handler(TypeHandler(Update, authorize), group=-1)
    app.add_handler(CommandHandler(["usage", "quota"], usage_command))
    app.add_handler(CallbackQueryHandler(usage_command, pattern=r"^usage:"))
    app.add_handler(CallbackQueryHandler(safe_dispatch, pattern=r"^pc:"))
    app.add_handler(CommandHandler(["start", "chats", "history", "refresh", "help", "accounts", "status"], safe_dispatch))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, safe_dispatch))
    async def stop_replies(application):
        tasks = list(application.bot_data.get("reply_tasks", ()))
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if isinstance(desktop, AccountDesktop):
            await desktop.stop_worker()

    app.post_stop = stop_replies
    return app
