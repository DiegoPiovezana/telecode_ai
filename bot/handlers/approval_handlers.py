"""Handlers de aprovação e solicitação de respostas."""

import logging
from typing import Dict, Any, Optional
from telegram import Update, Bot
from telegram.ext import ContextTypes
from config import Config
from bot.keyboards import approval_keyboard, user_input_keyboard

logger = logging.getLogger(__name__)

# Respostas pendentes: user_id -> request_id
pending_user_inputs: Dict[int, str] = {}

class ApprovalManager:
    def __init__(self, bot: Bot, app_server_client):
        self.bot = bot
        self.client = app_server_client

    async def handle_server_request(self, request_id: str, method: str, params: Dict[str, Any]) -> None:
        """Encaminha solicitações do servidor ao Telegram."""
        state = Config.load_state()
        authorized_users = [state["owner_user_id"]] if state.get("owner_user_id") else []
        if not authorized_users:
            logger.warning("Nenhum usuário autorizado para receber a solicitação.")
            return

        target_user = authorized_users[0]

        if method in ("item/commandExecution/requestApproval", "commandExecutionRequestApproval", "execCommandApproval"):
            cmd = params.get("command") or params.get("cmd") or "Comando desconhecido"
            cwd = params.get("cwd") or ""
            reason = params.get("reason", "")
            
            text = (
                "⚠️ **Autorizar comando**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Comando: `{cmd}`\n"
                f"Pasta: `{cwd}`\n"
            )
            if reason:
                text += f"Motivo: _{reason}_\n"
            text += "\nAutoriza este comando?"

            kb = approval_keyboard(request_id)
            try:
                await self.bot.send_message(
                    chat_id=target_user,
                    text=text,
                    reply_markup=kb,
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Falha ao enviar a solicitação de aprovação: {e}")

        elif method in ("item/fileChange/requestApproval", "fileChangeRequestApproval", "applyPatchApproval"):
            patch = params.get("patch", "")[:500]
            cwd = params.get("cwd", "")
            text = (
                "⚠️ **Autorizar alterações**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Pasta: `{cwd}`\n"
                f"```diff\n{patch}\n```\n"
                "Autoriza estas alterações?"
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
                logger.error(f"Falha ao enviar a aprovação de alterações: {e}")

        elif method in ("item/tool/requestUserInput", "toolRequestUserInput"):
            questions = params.get("questions", [])
            q_text = "\n".join([q.get("question", "") for q in questions]) if questions else "O Codex precisa de uma resposta."
            options = []
            if questions and "options" in questions[0]:
                options = questions[0]["options"]

            text = (
                "❓ **Pergunta do Codex**\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{q_text}\n"
            )
            if options:
                kb = user_input_keyboard(request_id, options)
                await self.bot.send_message(chat_id=target_user, text=text, reply_markup=kb)
            else:
                pending_user_inputs[target_user] = request_id
                text += "\n_Envie sua resposta:_"
                await self.bot.send_message(chat_id=target_user, text=text, parse_mode="Markdown")

async def approval_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Processa o botão Aprovar ou Recusar."""
    query = update.callback_query
    await query.answer()
    data = query.data

    parts = data.split(":")
    action = parts[1]      # aceitar ou recusar
    request_id = parts[2]  # ID da solicitação RPC

    decision = "accept" if action == "accept" else "reject"
    try:
        app_server_client.respond_approval(request_id, decision=decision)
        status_text = "✅ **Aprovado.**" if decision == "accept" else "❌ **Recusado.**"
        orig_text = query.message.text or ""
        await query.edit_message_text(f"{orig_text}\n\n{status_text}", parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Falha ao responder à aprovação: {e}")
        await query.edit_message_text(f"❌ Erro ao enviar decisão: {e}")

async def user_input_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Processa a opção de toolRequestUserInput."""
    query = update.callback_query
    await query.answer()
    data = query.data

    parts = data.split(":")
    request_id = parts[1]
    opt_idx = int(parts[2])

    try:
        # Usa o texto completo da opção original.
        request = app_server_client.pending_server_requests.get(request_id, {})
        questions = request.get("params", {}).get("questions", [])
        options = questions[0].get("options") or [] if questions else []
        if opt_idx >= len(options):
            raise ValueError("Opção indisponível")
        option = options[opt_idx]
        chosen = option.get("label", "") if isinstance(option, dict) else str(option)
        # A opção permanece vinculada à solicitação pendente.

        app_server_client.respond_user_input(request_id, [chosen])
        await query.edit_message_text(
            f"{query.message.text}\n\n✅ Selecionado: **{chosen}**",
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"Falha ao enviar a opção de resposta: {e}")
        await query.edit_message_text(f"❌ Erro ao enviar opção: {e}")
