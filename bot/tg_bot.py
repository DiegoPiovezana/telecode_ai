"""Main Telegram Bot Runner and Handler Wiring."""

import logging
import asyncio
from telegram import Update, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes
)
from config import Config
from core.codex_app_server import CodexAppServerClient
from bot.handlers.auth_handlers import login_command, accounts_command, account_callback_query
from bot.handlers.project_handlers import projects_command, cd_command, project_callback_query
from bot.handlers.usage_handlers import usage_command
from bot.handlers.approval_handlers import ApprovalManager, approval_callback_query, user_input_callback_query
from bot.handlers.chat_handlers import (
    start_command,
    new_chat_command,
    resume_chat_command,
    stop_task_command,
    handle_text_message,
    handle_photo_message,
    chat_callback_query,
    register_stream_callbacks
)

logger = logging.getLogger(__name__)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show help guide."""
    text = (
        "📖 **Telegram Codex Bridge - Commands Guide**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "💬 **Chat & Coding:**\n"
        "  • `/new [prompt]` - Start a fresh chat / task in active project\n"
        "  • `/resume [id]` - Resume a previous chat\n"
        "  • `/chats` - Browse all recorded chat sessions\n"
        "  • `/stop` - Stop / cancel running task\n"
        "  • Send any text or screenshot to chat directly!\n\n"
        "👤 **Accounts & Login:**\n"
        "  • `/accounts` - View saved accounts & switch instantly\n"
        "  • `/login` - Add another OpenAI/ChatGPT account\n"
        "  • When you paste the login callback URL from your phone, I complete login automatically!\n\n"
        "📁 **Projects & Directories:**\n"
        "  • `/projects` - Browse & select active workspace folder\n"
        "  • `/cd <path>` - Set custom project directory\n\n"
        "📊 **Quotas & Stats:**\n"
        "  • `/usage` - Check rate limits, quota windows & activity\n"
        "━━━━━━━━━━━━━━━━━━━━━━"
    )
    await update.message.reply_text(text, parse_mode="Markdown")

def build_application(token: str, app_server_client: CodexAppServerClient) -> Application:
    """Build and configure the Telegram Bot Application."""
    app = Application.builder().token(token).build()

    # Wire stream callbacks
    register_stream_callbacks(app_server_client)

    # Wire approval manager for server-to-client requests
    approval_manager = ApprovalManager(app.bot, app_server_client)

    def on_srv_req(req_id: str, method: str, params: dict):
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    approval_manager.handle_server_request(req_id, method, params),
                    loop
                )
            else:
                asyncio.run(approval_manager.handle_server_request(req_id, method, params))
        except Exception as e:
            logger.error(f"Error dispatching server request to asyncio: {e}")

    app_server_client.on_server_request = on_srv_req

    # --- Register Commands ---
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("login", login_command))
    app.add_handler(CommandHandler("accounts", accounts_command))
    app.add_handler(CommandHandler("projects", projects_command))
    app.add_handler(CommandHandler("cd", cd_command))
    app.add_handler(CommandHandler("new", lambda u, c: new_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("resume", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("chats", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("sessions", lambda u, c: resume_chat_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("stop", lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("cancel", lambda u, c: stop_task_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("usage", lambda u, c: usage_command(u, c, app_server_client)))
    app.add_handler(CommandHandler("quota", lambda u, c: usage_command(u, c, app_server_client)))

    # --- Register Callbacks ---
    app.add_handler(CallbackQueryHandler(account_callback_query, pattern=r"^acc:"))
    app.add_handler(CallbackQueryHandler(project_callback_query, pattern=r"^proj:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: approval_callback_query(u, c, app_server_client), pattern=r"^appr:"))
    app.add_handler(CallbackQueryHandler(lambda u, c: user_input_callback_query(u, c, app_server_client), pattern=r"^uinput:"))
    app.add_handler(CallbackQueryHandler(
        lambda u, c: chat_callback_query(u, c, app_server_client),
        pattern=r"^(menu:|task:|thread:|threads:|set:)"
    ))

    # --- Register Message Handlers ---
    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        lambda u, c: handle_text_message(u, c, app_server_client)
    ))
    app.add_handler(MessageHandler(
        filters.PHOTO,
        lambda u, c: handle_photo_message(u, c, app_server_client)
    ))

    return app

async def set_bot_commands(bot) -> None:
    """Register command hints in Telegram UI."""
    commands = [
        BotCommand("start", "Main menu & status"),
        BotCommand("new", "Start new chat / task"),
        BotCommand("resume", "Resume past chat"),
        BotCommand("chats", "Browse all chat sessions"),
        BotCommand("stop", "Interrupt active task"),
        BotCommand("accounts", "Switch / manage accounts"),
        BotCommand("login", "Login new account"),
        BotCommand("projects", "Select active project"),
        BotCommand("cd", "Change working directory"),
        BotCommand("usage", "Check quota & token usage"),
        BotCommand("help", "Help & guide"),
    ]
    try:
        await bot.set_my_commands(commands)
    except Exception as e:
        logger.warning(f"Could not register bot commands with Telegram: {e}")
