"""Approval and User Input Request Handlers."""

import logging
from typing import Dict, Any, Optional
from telegram import Update, Bot
from telegram.ext import ContextTypes
from config import Config
from bot.keyboards import approval_keyboard, user_input_keyboard

logger = logging.getLogger(__name__)

# Pending user input requests: user_id -> request_id
pending_user_inputs: Dict[int, str] = {}

class ApprovalManager:
    def __init__(self, bot: Bot, app_server_client):
        self.bot = bot
        self.client = app_server_client

    async def handle_server_request(self, request_id: str, method: str, params: Dict[str, Any]) -> None:
        """Route server-to-client requests to Telegram."""
        state = Config.load_state()
        authorized_users = state.get("authorized_users", [])
        if not authorized_users:
            logger.warning("No authorized users to send approval request to.")
            return

        target_user = authorized_users[0]

        if method in ("commandExecutionRequestApproval", "execCommandApproval"):
            cmd = params.get("command") or params.get("cmd") or "Unknown command"
            cwd = params.get("cwd") or ""
            reason = params.get("reason", "")
            
            text = (
                "⚠️ **Command Execution Approval Required**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Command: `{cmd}`\n"
                f"Directory: `{cwd}`\n"
            )
            if reason:
                text += f"Reason: _{reason}_\n"
            text += "\nDo you approve executing this command?"

            kb = approval_keyboard(request_id)
            try:
                await self.bot.send_message(
                    chat_id=target_user,
                    text=text,
                    reply_markup=kb,
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Failed to send approval message: {e}")

        elif method in ("fileChangeRequestApproval", "applyPatchApproval"):
            patch = params.get("patch", "")[:500]
            cwd = params.get("cwd", "")
            text = (
                "⚠️ **File Change Approval Required**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Directory: `{cwd}`\n"
                f"```diff\n{patch}\n```\n"
                "Do you approve applying these changes?"
            )
            kb = approval_keyboard(request_id)
            try:
                await self.bot.send_message(
                    chat_id=target_user,
                    text=text,
                    reply_markup=kb,
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Failed to send patch approval: {e}")

        elif method == "toolRequestUserInput":
            questions = params.get("questions", [])
            q_text = "\n".join([q.get("question", "") for q in questions]) if questions else "Codex is asking for input."
            options = []
            if questions and "options" in questions[0]:
                options = questions[0]["options"]

            text = (
                "❓ **Codex Input Request**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{q_text}\n"
            )
            if options:
                kb = user_input_keyboard(request_id, options)
                await self.bot.send_message(chat_id=target_user, text=text, reply_markup=kb)
            else:
                pending_user_inputs[target_user] = request_id
                text += "\n_Please reply directly with your answer:_"
                await self.bot.send_message(chat_id=target_user, text=text, parse_mode="Markdown")

async def approval_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Handle user clicking [Approve] or [Reject] button."""
    query = update.callback_query
    await query.answer()
    data = query.data

    parts = data.split(":")
    action = parts[1]      # accept or reject
    request_id = parts[2]  # RPC request id

    decision = "accept" if action == "accept" else "reject"
    try:
        app_server_client.respond_approval(request_id, decision=decision)
        status_text = "✅ **Approved by user.**" if decision == "accept" else "❌ **Rejected by user.**"
        orig_text = query.message.text or ""
        await query.edit_message_text(f"{orig_text}\n\n{status_text}", parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Failed to respond to approval: {e}")
        await query.edit_message_text(f"❌ Error submitting decision: {e}")

async def user_input_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Handle user clicking an option for toolRequestUserInput."""
    query = update.callback_query
    await query.answer()
    data = query.data

    parts = data.split(":")
    request_id = parts[1]
    opt_idx = int(parts[2])

    try:
        # Retrieve original option text from clicked button if possible
        chosen = f"Option {opt_idx + 1}"
        for row in query.message.reply_markup.inline_keyboard:
            for btn in row:
                if btn.callback_data == data:
                    chosen = btn.text
                    break

        app_server_client.respond_user_input(request_id, [chosen])
        await query.edit_message_text(
            f"{query.message.text}\n\n✅ Selected: **{chosen}**",
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"Failed to submit user input option: {e}")
        await query.edit_message_text(f"❌ Error submitting option: {e}")
