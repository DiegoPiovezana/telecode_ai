"""Painel de limites independente da conversa e da confirmação de envio."""

import asyncio
import logging
import secrets
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core.conversation_routes import project_key
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.desktop_usage import collect_usage
from core.usage_profiles import enroll, scope_for, verify_scope

logger = logging.getLogger(__name__)
PANEL_TTL = 600
PROMPT_INTERVAL = 30


async def respond(message, text, keyboard=None):
    await message.reply_text(text, protect_content=True, parse_mode=None,
                             disable_web_page_preview=True, reply_markup=keyboard)


def pages(blocks):
    body = time.strftime("Limites do Codex · %d/%m %H:%M (PC)")
    for block in blocks:
        if len((body + "\n\n" + block).encode("utf-16-le")) > 7600:
            yield body
            body = "Limites do Codex · continuação"
        body += "\n\n" + block
    yield body


async def show_usage(message, data, owner, scope, *, add=False):
    service = data["desktop"]
    gate = service.gate
    try:
        verify_scope(gate, owner, scope)
        if add:
            await respond(message, "Confirme no PC em até 90 segundos. Escolha o espaço no navegador "
                          "privado e confirme o cadastro no PC. Nunca envie código, senha ou link ao bot.")
            label, kind = await enroll(gate, owner, scope, from_telegram=True)
            verify_scope(gate, owner, scope)
            await respond(message, f"Conectada para limites · {workspace_label(kind)} · {label}")
        project = project_key(service.project) if hasattr(type(service), "routes") else None
        blocks = await collect_usage(gate, owner, scope, desktop=service.connector, project_ref=project)
        parts = list(pages(blocks))
        for part in parts[:-1]:
            verify_scope(gate, owner, scope)
            await respond(message, part)
        verify_scope(gate, owner, scope)
        nonce = secrets.token_urlsafe(12)
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("Atualizar limites", callback_data=f"usage:{nonce}:refresh")],
            [InlineKeyboardButton("Adicionar conta no PC", callback_data=f"usage:{nonce}:add")],
        ])
        data["usage_panel"] = (owner, scope, nonce, time.monotonic())
        await respond(message, parts[-1], keyboard)
    except Exception as exc:
        logger.warning("Limites não concluídos (%s)", type(exc).__name__)
        try:
            verify_scope(gate, owner, scope)
        except DesktopError:
            return
        notice = str(exc) if isinstance(exc, DesktopError) else "Operação indisponível. Confira o PC."
        await respond(message, notice + "\nUse /usage para tentar novamente.")


async def usage_command(update, context):
    user, chat = update.effective_user, update.effective_chat
    if not user or user.is_bot or not chat or chat.type != "private" or chat.id != user.id:
        return
    data = context.bot_data
    try:
        scope = scope_for(data["desktop"].gate, user.id)
    except DesktopError:
        return
    query = update.callback_query
    add = False
    now = time.monotonic()
    if query and query.data.startswith("usage:"):
        state = data.get("usage_panel")
        parts = query.data.split(":")
        if (not state or len(parts) != 3 or parts[2] not in ("add", "refresh")
                or state[:3] != (user.id, scope, parts[1]) or now - state[3] > PANEL_TTL):
            await query.answer("Painel expirado. Use /usage.", show_alert=True)
            return
        add = parts[2] == "add"
        if add and now - data.get("usage_prompt", -PROMPT_INTERVAL) < PROMPT_INTERVAL:
            await query.answer("Aguarde 30 segundos antes de outro cadastro.", show_alert=True)
            return
        data.pop("usage_panel")
        await query.answer()
    current = data.get("usage_task")
    if current and not current.done():
        await respond(update.effective_message, "Já há uma consulta ou cadastro em andamento.")
        return
    if add:
        data["usage_prompt"] = now
    # O mesmo conjunto é cancelado por /lock e no encerramento do bot.
    tasks = data.setdefault("reply_tasks", set())
    task = asyncio.create_task(show_usage(update.effective_message, data, user.id, scope, add=add))
    data["usage_task"] = task
    tasks.add(task)

    def finished(done):
        tasks.discard(done)
        if data.get("usage_task") is done:
            data.pop("usage_task")
        if not done.cancelled() and (error := done.exception()):
            logger.warning("Resposta de limites indisponível (%s)", type(error).__name__)

    task.add_done_callback(finished)
