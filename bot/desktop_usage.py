"""Limites independentes do envio. O cadastro só começa no menu de contas."""

import asyncio
import logging
import time

from bot.limit_cards import limit_card
from bot.telegram_rich import DIVIDER, content, reply_rich
from bot.private_menu import pin_target, refresh_pin
from bot.desktop_ui import ACCOUNTS, HOME, order_button, ordering, quick_keys, styled
from core.conversation_routes import project_key
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.desktop_usage import collect_usage
from core.login_clipboard import COPY_SECONDS
from core.telegram_settings import copy_allowed, names, registered_name
from core.usage_profiles import enroll, scope_for, verify_scope
from core.usage_rpc import login_destinations

logger = logging.getLogger(__name__)
PROMPT_INTERVAL = 30


async def respond(message, gate, owner, text, keyboard=None, *, limits=False):
    protect = not copy_allowed(gate, owner)
    if await reply_rich(message, content(text, limits=limits), protect, keyboard):
        return
    await message.reply_text(text, protect_content=protect, reply_markup=keyboard, **styled(text))


def pages(blocks, priority=True, summary=""):
    body = time.strftime("📊 Limites do Codex\n🕒 %d/%m às %H:%M · horário do PC")
    body += "\n" + ("⚡ Prioridade de uso" if priority else "🔤 Ordem por apelido")
    if summary:
        body += "\n\n" + summary
    for block in blocks:
        title, sep, rest = block.partition("\n")
        if sep:
            origin, sep, details = rest.partition("\n")
            block = f"👤 {title}\n{origin}" + ("\n\n" + details if sep else "")
        divider = f"\n\n{DIVIDER}\n\n"
        if len((body + divider + block).encode("utf-16-le")) > 7600:
            yield body
            body = "📊 Limites do Codex · continuação"
        body += divider + block
    yield body


async def show_login_options(update, context, panel, scope):
    verify_scope(context.bot_data["desktop"].gate, update.effective_user.id, scope)
    options = login_destinations()
    buttons = [(("📋 " if key == "copy" else "🕶 " if key.startswith("private_") else "🌐 ") + name,
                ("enroll", scope, key)) for key, name in options.items()]
    hint = "" if any(k.startswith("private_") for k in options) else (
        "\n\nModo anônimo indisponível para o navegador padrão. Use Copiar link no PC.")
    await panel(update, context, "➕ Adicionar conta\n\nOnde quer fazer o login?\n\n"
                "As primeiras opções usam o navegador normal e podem aproveitar um login existente. Confira a conta no PC. "
                "Confirme no Windows. O link fica no computador.\n\n"
                "O cadastro libera apenas a consulta de limites." + hint, buttons + [ACCOUNTS, HOME])


async def show_usage(message, data, owner, scope, *, destination=None, context=None):
    data.pop("account_display", None)
    service = data["desktop"]
    gate = service.gate
    back = quick_keys([[("👤 Contas", "accounts"), ("🏠 Menu", "home")]])
    try:
        verify_scope(gate, owner, scope)
        if destination:
            prompt = ("Aguarde o aviso de cópia antes de colar o link no PC. A cópia substituirá a anterior."
                      if destination == "copy" else "Confira a conta e escolha o espaço na janela aberta no PC.")
            await respond(message, gate, owner, "🔐 Confirme no PC em até 90 segundos\n\n"
                          f"{prompt}\n\nConfira o cadastro no computador. Não envie códigos, senhas ou links aqui.")
            verify_scope(gate, owner, scope)

            async def copied():
                verify_scope(gate, owner, scope)
                await respond(message, gate, owner, "📋 Link copiado no PC\n\n"
                              f"Cole na barra de endereço de uma janela deste PC em até {COPY_SECONDS} segundos. "
                              "Não compartilhe o link.")

            tag, kind = await enroll(gate, owner, scope, from_telegram=True, destination=destination, on_copied=copied)
            name = registered_name(gate, owner, scope, tag)
            verify_scope(gate, owner, scope)
            await respond(message, gate, owner, f"✅ Conta conectada para limites\n\n👤 {name} · {workspace_label(kind)}\n\n"
                          "Em Contas, escolha um apelido e autorize o projeto para enviar mensagens.", back)
            return
        project = project_key(service.project) if hasattr(type(service), "routes") else None
        priority = ordering(data, scope)
        target = pin_target(context, owner) if context else None
        started = time.monotonic()
        balances, overview = {}, {}
        blocks = await collect_usage(gate, owner, scope, desktop=service.connector, project_ref=project,
                                     nicknames=names(gate, owner), priority=priority, balances=balances, overview_data=overview,
                                     render_limits=limit_card)
        if overview:
            data["capacity"] = (scope, service.project, time.monotonic(), overview["compact"])
        else:
            data.pop("capacity", None)
        parts = list(pages(blocks, priority, overview.get("text", "")))
        for part in parts[:-1]:
            verify_scope(gate, owner, scope)
            await respond(message, gate, owner, part, limits=True)
        verify_scope(gate, owner, scope)
        keyboard = quick_keys([[("🔄 Atualizar limites", "usage")], [order_button(priority, "usage")],
                               [("📈 Gráficos de consumo", "charts"), ("🔔 Alerta geral", "capacity")],
                               [("👤 Contas", "accounts"), ("🏠 Menu", "home")]])
        await respond(message, gate, owner, parts[-1], keyboard, limits=True)
        if target and target[2] in balances:
            verify_scope(gate, owner, scope)
            await refresh_pin(context, owner, target=target, started=started, balances=balances[target[2]])
        if "forum" in data:
            await data["forum"].refresh_usage(owner, scope, balances, started)
    except Exception as exc:
        logger.warning("Operação de limites interrompida (%s)", type(exc).__name__)
        try:
            verify_scope(gate, owner, scope)
        except DesktopError:
            return
        notice = str(exc) if isinstance(exc, DesktopError) else "Operação indisponível. Confira o PC."
        await respond(message, gate, owner, "⚠️ Não foi possível concluir\n\n" + notice, back)


async def usage_command(update, context, *, enrollment_scope=None, destination=None):
    user, chat = update.effective_user, update.effective_chat
    if not user or user.is_bot or not chat or chat.type != "private" or chat.id != user.id:
        return
    data = context.bot_data
    try:
        scope = scope_for(data["desktop"].gate, user.id)
    except DesktopError:
        return
    query = update.callback_query
    add = enrollment_scope is not None
    if query and isinstance(query.data, str) and query.data.startswith("usage:"):
        # Painéis de versões anteriores não autorizam abrir um login.
        if not query.data.endswith(":refresh"):
            await query.answer("Botão expirado. O cadastro agora fica em /accounts.", show_alert=True)
            return
        await query.answer()
    if add and enrollment_scope != scope:
        raise DesktopError("O pareamento mudou. Abra /accounts novamente.")
    if (add and destination not in login_destinations()) or (not add and destination is not None):
        raise DesktopError("Escolha novamente o destino em /accounts.")
    now = time.monotonic()
    current = data.get("usage_task")
    if current and not current.done():
        await respond(update.effective_message, data["desktop"].gate, user.id, "⏳ Já há uma consulta ou cadastro em andamento.")
        return
    if add:
        if now - data.get("usage_prompt", -PROMPT_INTERVAL) < PROMPT_INTERVAL:
            raise DesktopError("Aguarde 30 segundos antes de outro cadastro.")
        if getattr(data["desktop"], "running", None) or (
                hasattr(type(data["desktop"]), "routes") and data["desktop"].outbox.busy()):
            raise DesktopError("Conclua o envio em /status antes de conectar uma conta.")
        data["usage_prompt"] = now
    tasks = data.setdefault("reply_tasks", set())
    task = asyncio.create_task(show_usage(update.effective_message, data, user.id, scope, destination=destination, context=context))
    data["usage_task"] = task
    tasks.add(task)

    def finished(done):
        tasks.discard(done)
        if data.get("usage_task") is done:
            data.pop("usage_task")
        if not done.cancelled() and (error := done.exception()):
            logger.warning("Resposta de limites indisponível (%s)", type(error).__name__)

    task.add_done_callback(finished)
