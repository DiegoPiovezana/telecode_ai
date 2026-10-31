"""Project Selection and Directory Navigation Handlers."""

import logging
from pathlib import Path
from typing import Optional
from telegram import Update
from telegram.ext import ContextTypes
from config import Config
from core.project_manager import ProjectManager
from bot.keyboards import projects_keyboard, browse_keyboard, main_menu_keyboard, path_hash

logger = logging.getLogger(__name__)

project_manager = ProjectManager()
project_path_map = {}

def get_path_by_hash(h: str) -> Optional[str]:
    for p in project_manager.list_known_projects():
        if path_hash(p["path"]) == h:
            return p["path"]
    return project_path_map.get(h)

async def projects_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show known projects and active working directory."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        await update.message.reply_text("⛔ Unauthorized user.")
        return

    active = project_manager.get_active_project()
    projects = project_manager.list_known_projects()

    for p in projects:
        project_path_map[path_hash(p["path"])] = p["path"]

    text = (
        "📁 **Codex Project Manager**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Active Project: `{active}`\n\n"
        "Select a project below to set Codex's working directory, "
        "or browse folders / use `/cd <path>` to specify any directory:"
    )
    kb = projects_keyboard(projects)

    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")

async def cd_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manually set project directory with /cd <path>."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        await update.message.reply_text("⛔ Unauthorized user.")
        return

    if not context.args:
        curr = project_manager.get_active_project()
        await update.message.reply_text(f"📁 Current project directory:\n`{curr}`\n\nUsage: `/cd <path>`", parse_mode="Markdown")
        return

    target_path = " ".join(context.args).strip().strip('"').strip("'")
    try:
        p = project_manager.set_active_project(target_path)
        await update.message.reply_text(
            f"✅ **Active project updated!**\n\n📁 Working Directory: `{p}`\n\nCodex will now run commands and edit files in this project.",
            parse_mode="Markdown",
            reply_markup=main_menu_keyboard()
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Error setting directory: {e}")

async def project_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle project selection and browsing callbacks."""
    query = update.callback_query
    await query.answer()
    data = query.data

    if data.startswith("proj:set:"):
        h = data.split(":")[-1]
        p_str = get_path_by_hash(h)
        if not p_str:
            await query.edit_message_text("❌ Path not found.")
            return

        try:
            active = project_manager.set_active_project(p_str)
            await query.edit_message_text(
                f"✅ **Project Activated!**\n\n📁 Working Directory:\n`{active}`\n\nNew chats and tasks will run here.",
                reply_markup=main_menu_keyboard(),
                parse_mode="Markdown"
            )
        except Exception as e:
            await query.edit_message_text(f"❌ Failed to activate project: {e}")
        return

    if data.startswith("proj:browse:"):
        # Start browsing from current project or C:\DEV
        info = project_manager.browse_directory(None)
        kb = browse_keyboard(info, project_path_map)
        await query.edit_message_text(
            f"📂 **Directory Browser**\n\nCurrent: `{info['current_path']}`",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data.startswith("proj:nav:"):
        h = data.split(":")[-1]
        target = project_path_map.get(h)
        if not target:
            await query.edit_message_text("❌ Directory not found.")
            return

        info = project_manager.browse_directory(target)
        kb = browse_keyboard(info, project_path_map)
        await query.edit_message_text(
            f"📂 **Directory Browser**\n\nCurrent: `{info['current_path']}`",
            reply_markup=kb,
            parse_mode="Markdown"
        )
