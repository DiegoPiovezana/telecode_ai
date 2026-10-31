"""Usage and Quota Handlers."""

import logging
from telegram import Update
from telegram.ext import ContextTypes
from config import Config
from core.usage_tracker import UsageTracker
from bot.keyboards import main_menu_keyboard

logger = logging.getLogger(__name__)

async def usage_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client=None) -> None:
    """Show usage report, limits, quotas, and turn history."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        await update.message.reply_text("⛔ Unauthorized user.")
        return

    tracker = UsageTracker(app_server_client=app_server_client)
    report = tracker.format_usage_report()

    if update.callback_query:
        await update.callback_query.edit_message_text(
            report,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            report,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )
