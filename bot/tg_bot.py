"""Inicialização do bot e registro dos handlers."""

import logging
import asyncio
from telegram import Update, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
    TypeHandler,
    ApplicationHandlerStop
)
from core.access_key import AccessGate, KEY_FILE
from config import Config
from core.codex_app_server import CodexAppServerClient
from bot.handlers.auth_handlers import login_command, cancel_login_command, accounts_command, account_callback_query
from bot.handlers.project_handlers import projects_command, cd_command, project_callback_query
from bot.handlers.usage_handlers import usage_command, banked_reset_command, banked_reset_callback
from bot.handlers.approval_handlers import ApprovalManager, approval_callback_query, user_input_callback_query
from bot.handlers.chat_handlers import (
    start_command,
    new_chat_command,
    resume_chat_command,
    stop_task_command,
    list_active_chats_command,
    model_command,
    handle_text_message,
    handle_photo_message,
    handle_audio_message,
    handle_document_message,
    queue_command,
    steer_command,
    chat_callback_query,
    register_stream_callbacks
)

logger = logging.getLogger(__name__)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Exibe a ajuda."""
    text = (
        "📖 **Codex no Telegram**\n\n"
        "Envie textos, fotos e áudios e toque em Enviar tudo.\n\n"
        "• `/new [pedido]` — Nova conversa no projeto atual\n"
        "• `/chats` ou `/resume [id]` — Abrir conversa\n"
        "• `/stop` — Parar tarefa\n"
        "• `/draft` ou `/send` — Ver rascunho\n"
        "• `/queue <pedido>` — Adicionar à fila\n"
        "• `/steer <instrução>` — Orientar tarefa em andamento\n"
        "• `/model` — Modelo e raciocínio\n"
        "• `/accounts` — Entrar com ChatGPT ou trocar conta\n"
        "• `/projects` ou `/cd <caminho>` — Escolher projeto\n"
        "• `/usage` — Uso e limites\n"
        "• `/bankedreset` — Renovações guardadas"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

def build_application(token: str, app_server_client: CodexAppServerClient) -> Application:
    """Monta e configura o bot do Telegram."""
    app = Application.builder().token(token).build()
    app.bot_data["app_server_client"] = app_server_client

    access_gate = AccessGate()

    async def authorize(update, context):
        app.bot_data["event_loop"] = asyncio.get_running_loop()
        user, chat = update.effective_user, update.effective_chat
        if not user or not chat or chat.type != "private" or not Config.is_user_allowed(user.id, user.username):
            raise ApplicationHandlerStop

        message = update.effective_message
        text = (message.text or "") if message else ""
        parts = text.split(maxsplit=1)
        command = parts[0].split("@")[0].lower() if parts else ""
        if command == "/unlock":
            # Apaga a chave da conversa quando a exclusão é permitida.
            if message:
                try:
                    await message.delete()
                except Exception:
                    pass
            if len(parts) != 2:
                response = "Envie /unlock seguido da sua chave de acesso."
            else:
                _, response = access_gate.unlock(user.id, parts[1].strip())
            await context.bot.send_message(chat_id=chat.id, text=response)
            raise ApplicationHandlerStop
        if command == "/lock":
            access_gate.lock(user.id)
            await context.bot.send_message(chat_id=chat.id, text="🔒 Acesso bloqueado.")
            raise ApplicationHandlerStop
        if not access_gate.is_unlocked(user.id):
            if update.callback_query:
                await update.callback_query.answer("Envie /unlock e sua chave para liberar o acesso.", show_alert=True)
            elif message:
                await message.reply_text("🔒 Envie /unlock seguido da sua chave de acesso.")
            raise ApplicationHandlerStop

    app.add_handler(TypeHandler(Update, authorize), group=-1)

    # Registra callbacks de transmissão
    register_stream_callbacks(app_server_client)

    # Registra o gerenciador de aprovações do servidor
    approval_manager = ApprovalManager(app.bot, app_server_client)

    def on_srv_req(req_id: str, method: str, params: dict):
        loop = app.bot_data.get("event_loop")
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(
                approval_manager.handle_server_request(req_id, method, params), loop)
        else:
            logger.error("Não foi possível entregar a solicitação: loop do Telegram indisponível")

    app_server_client.on_server_request = on_srv_req

    from bot.handlers.composer import composer_callback, send_command

    # --- Registra comandos ---
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("login", login_command))
    app.add_handler(CommandHandler("cancel_login", cancel_login_command))
    app.add_handler(CommandHandler("accounts", accounts_command))
    app.add_handler(CommandHandler("projects", projects_command))
    app.add_handler(CommandHandler("cd", cd_command))
    app.add_handler(CommandHandler("new", lambda u, c: new_chat_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler("resume", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("chats", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("sessions", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("model", lambda u, c: model_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler("queue", queue_command))
    app.add_handler(CommandHandler("send", lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("draft", lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("voice", lambda u, c: send_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("steer", lambda u, c: steer_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("active", lambda u, c: list_active_chats_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler("stop", lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("cancel", lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("usage", lambda u, c: usage_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler("quota", lambda u, c: usage_command(u, c, app_server_client), block=False))
    app.add_handler(CommandHandler("bankedreset", lambda u, c: banked_reset_command(u, c, app_server_client), block=False))

    # --- Registra callbacks ---
    app.add_handler(CallbackQueryHandler(lambda u, c: banked_reset_callback(u, c, app_server_client), pattern=r"^banked:", block=False))
    app.add_handler(CallbackQueryHandler(lambda u, c: composer_callback(u, c, app_server_client), pattern=r"^draft:", block=False))
    app.add_handler(CallbackQueryHandler(account_callback_query, pattern=r"^acc:"))
    app.add_handler(CallbackQueryHandler(project_callback_query, pattern=r"^proj:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: approval_callback_query(u, c, app_server_client), pattern=r"^appr:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: user_input_callback_query(u, c, app_server_client), pattern=r"^uinput:"))
    app.add_handler(CallbackQueryHandler(
        lambda u, c: chat_callback_query(u, c, app_server_client),
        pattern=r"^(menu:|task:|thread:|threads:|set:|mset:|mchat:|qact:|history:|agents:|agentmode:|compose:)", block=False
    ))

    # --- Registra handlers de mensagens ---
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        lambda u, c: handle_text_message(u, c, app_server_client), block=False
    ))
    app.add_handler(MessageHandler(
        filters.PHOTO,
        lambda u, c: handle_photo_message(u, c, app_server_client), block=False
    ))

    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, lambda u, c: handle_audio_message(u, c, app_server_client), block=False))

    app.add_handler(MessageHandler(
        filters.Document.ALL,
        lambda u, c: handle_document_message(u, c, app_server_client), block=False
    ))

    return app

async def set_bot_commands(bot) -> None:
    """Registra as descrições dos comandos no Telegram."""
    commands = [
        BotCommand("start", "Menu e status"),
        BotCommand("draft", "Ver texto, fotos e áudios antes de enviar"),
        BotCommand("send", "Abrir rascunho para enviar tudo junto"),
        BotCommand("voice", "Enviar áudio ao Codex"),
        BotCommand("unlock", "Liberar acesso com sua chave"),
        BotCommand("lock", "Bloquear acesso"),
        BotCommand("new", "Criar conversa ou tarefa"),
        BotCommand("resume", "Retomar conversa"),
        BotCommand("chats", "Ver conversas"),
        BotCommand("stop", "Parar tarefa atual"),
        BotCommand("active", "Trocar de conversa"),
        BotCommand("model", "Escolher modelo da conversa"),
        BotCommand("queue", "Adicionar mensagem à fila"),
        BotCommand("steer", "Orientar tarefa em andamento"),
        BotCommand("accounts", "Login por link e contas salvas"),
        BotCommand("login", "Gerar novo link de login ChatGPT"),
        BotCommand("cancel_login", "Cancelar o login em andamento"),
        BotCommand("projects", "Escolher projeto"),
        BotCommand("cd", "Trocar pasta"),
        BotCommand("usage", "Ver uso e limites"),
        BotCommand("bankedreset", "Consultar e usar uma renovação guardada"),
        BotCommand("help", "Ajuda"),
    ]
    try:
        await bot.set_my_commands(commands)
    except Exception as e:
        logger.warning(f"Não foi possível registrar os comandos no Telegram: {e}")
