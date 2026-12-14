"""Pareamento feito no PC. Nenhuma mensagem recebida habilita uma conta."""

import asyncio

from telegram import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationHandlerStop

from core.access_key import AccessGate


async def authorize(update, context):
    user, chat = update.effective_user, update.effective_chat
    if (not user or user.is_bot or not chat or chat.type != "private" or chat.id != user.id
            or not (update.message or update.callback_query)):
        raise ApplicationHandlerStop

    gate = AccessGate()
    owner = gate.paired_user_id()
    command = ""
    if update.message and update.message.text:
        command = update.message.text.split(maxsplit=1)[0].split("@")[0].lower() if update.message.text.strip() else ""
    if owner is not None and user.id != owner:
        raise ApplicationHandlerStop
    if command == "/id" or (owner is None and command == "/start"):
        await update.message.reply_text(
            f"Seu ID do Telegram\n<code>{user.id}</code>\n\n"
            + ("Esta conta já está pareada." if owner else "Copie o número e confirme no PC para liberar o acesso."),
            parse_mode="HTML", protect_content=False,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("Copiar ID", copy_text=CopyTextButton(text=str(user.id)))
            ]]))
        raise ApplicationHandlerStop
    if owner != user.id:
        raise ApplicationHandlerStop
    if command == "/lock":
        gate.unpair()
        for task in list(context.application.bot_data.get("reply_tasks", ())):
            task.cancel()
        service = context.application.bot_data.get("desktop")
        if service is not None and hasattr(type(service), "stop_worker"):
            await service.stop_worker()
        context.user_data.clear()
        await update.message.reply_text("Acesso revogado. Para voltar, pareie novamente no PC.")
        raise ApplicationHandlerStop
    if command == "/unlock":
        try:
            await update.message.delete()
        except Exception:
            pass
        await context.bot.send_message(chat_id=user.id, text="O pareamento é feito no PC. Não envie chaves aqui.")
        raise ApplicationHandlerStop
    context.application.bot_data["event_loop"] = asyncio.get_running_loop()
