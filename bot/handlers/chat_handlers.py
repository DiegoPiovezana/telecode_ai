"""Chat, Task Execution, and Streaming Message Handlers."""

import os
import json
import time
import asyncio
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from telegram import Update, Bot
from telegram.ext import ContextTypes
from telegram.error import BadRequest
from config import Config, BASE_DIR
from core.project_manager import ProjectManager
from core.account_manager import AccountManager
from bot.keyboards import (
    main_menu_keyboard,
    running_task_keyboard,
    threads_keyboard,
    settings_keyboard
)
from bot.handlers.auth_handlers import handle_oauth_callback_input
from bot.handlers.approval_handlers import pending_user_inputs

logger = logging.getLogger(__name__)

project_manager = ProjectManager()
account_manager = AccountManager()

# Stream state per thread: thread_id -> dict
active_streams: Dict[str, Dict[str, Any]] = {}

async def safe_edit_text(query, text: str, reply_markup=None, parse_mode: str = "Markdown") -> None:
    """Edit message text safely ignoring 'message is not modified' errors."""
    try:
        await query.edit_message_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except BadRequest as be:
        if "not modified" not in str(be).lower():
            logger.warning(f"safe_edit_text error: {be}")
    except Exception as e:
        logger.warning(f"safe_edit_text general error: {e}")

async def safe_edit_markup(query, reply_markup) -> None:
    """Edit reply markup safely ignoring 'message is not modified' errors."""
    try:
        await query.edit_message_reply_markup(reply_markup=reply_markup)
    except BadRequest as be:
        if "not modified" not in str(be).lower():
            logger.warning(f"safe_edit_markup error: {be}")
    except Exception as e:
        logger.warning(f"safe_edit_markup general error: {e}")

def register_stream_callbacks(app_server_client) -> None:
    """Attach delta and completion listeners to the Codex client."""
    def on_delta(thread_id: str, delta: str) -> None:
        if thread_id in active_streams:
            active_streams[thread_id]["text"] += delta
        elif len(active_streams) == 1:
            list(active_streams.values())[0]["text"] += delta

    def on_cmd_delta(thread_id: str, delta: str) -> None:
        if thread_id in active_streams:
            active_streams[thread_id]["text"] += f"\n`{delta}`"
        elif len(active_streams) == 1:
            list(active_streams.values())[0]["text"] += f"\n`{delta}`"

    def on_done(thread_id: str, data: Dict[str, Any]) -> None:
        if thread_id in active_streams:
            active_streams[thread_id]["is_complete"] = True
        else:
            for s in active_streams.values():
                s["is_complete"] = True

    app_server_client.on_agent_message_delta = on_delta
    app_server_client.on_command_output_delta = on_cmd_delta
    app_server_client.on_turn_completed = on_done

def get_recent_sessions(limit: int = 50) -> List[Dict[str, Any]]:
    """Read recent sessions directly from ~/.codex/session_index.jsonl."""
    idx_file = Config.CODEX_HOME / "session_index.jsonl"
    sessions = []
    if idx_file.is_file():
        try:
            with open(idx_file, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            sessions.append(json.loads(line))
                        except Exception:
                            pass
        except Exception as e:
            logger.warning(f"Error reading session_index: {e}")
    sessions.reverse()
    return sessions[:limit]

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command and display main menu."""
    user = update.effective_user
    Config.is_user_allowed(user.id)  # Auto-registers owner if first user

    active_acc = account_manager.get_active_account()
    email = active_acc.get("email", "Not Logged In") if active_acc else "Not Logged In"
    active_proj = project_manager.get_active_project()

    state = Config.load_state()
    model = state.get("model", Config.DEFAULT_MODEL)
    active_thread = state.get("active_thread_id")

    text = (
        f"🤖 **Codex Telegram Bridge**\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👋 Welcome, **{user.first_name}**!\n\n"
        f"👤 **Account**: `{email}`\n"
        f"📁 **Project**: `{active_proj.name}`\n"
        f"📂 **Path**: `{active_proj}`\n"
        f"🤖 **Model**: `{model}`\n"
    )
    if active_thread:
        text += f"💬 **Current Chat**: `{active_thread[:8]}...`\n"

    text += (
        f"\n━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Send any message or prompt to talk to Codex directly from your phone!\n"
        f"Use the buttons below to switch accounts, projects, or view quotas."
    )

    if update.callback_query:
        await safe_edit_text(
            update.callback_query,
            text,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            text,
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )

async def new_chat_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Start a brand new chat session in the active project directory."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        return

    active_proj = project_manager.get_active_project()
    state = Config.load_state()
    model = state.get("model", Config.DEFAULT_MODEL)
    sandbox = state.get("sandbox", Config.DEFAULT_SANDBOX)
    approval = state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY)

    status_msg = None
    if update.callback_query:
        await update.callback_query.answer()
        status_msg = await update.callback_query.message.reply_text("⏳ Initializing new Codex session...")
    else:
        status_msg = await update.message.reply_text("⏳ Initializing new Codex session...")

    try:
        thread_id = app_server_client.start_thread(
            cwd=str(active_proj),
            model=model,
            sandbox=sandbox,
            approval_policy=approval
        )
        state["active_thread_id"] = thread_id
        Config.save_state(state)

        initial_prompt = " ".join(context.args) if context and context.args else None
        if initial_prompt:
            await status_msg.edit_text(f"🚀 New chat `{thread_id[:8]}` started!\n\nPrompt: _{initial_prompt}_", parse_mode="Markdown")
            await execute_turn(update, context, app_server_client, thread_id, initial_prompt)
        else:
            await status_msg.edit_text(
                f"💬 **New Chat Started!**\n\n"
                f"Session ID: `{thread_id}`\n"
                f"📁 Project: `{active_proj.name}`\n"
                f"🤖 Model: `{model}`\n\n"
                f"What would you like me to do? Simply reply with your instruction.",
                parse_mode="Markdown"
            )
    except Exception as e:
        logger.error(f"Failed to start thread: {e}")
        await status_msg.edit_text(f"❌ Failed to start session: {e}")

async def resume_chat_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Show session picker or resume specified session."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        return

    # Check if thread_id passed as arg
    if context and context.args:
        t_id = context.args[0].strip()
        state = Config.load_state()
        state["active_thread_id"] = t_id
        Config.save_state(state)
        try:
            app_server_client.resume_thread(t_id)
        except Exception:
            pass
        await update.message.reply_text(f"✅ Resumed session `{t_id}`! You can now send messages to continue.", parse_mode="Markdown")
        return

    # Otherwise show picker
    sessions = get_recent_sessions(limit=30)
    if not sessions:
        try:
            threads = app_server_client.list_threads(limit=30)
            sessions = threads
        except Exception:
            pass

    if not sessions:
        text = "No previous sessions found. Start a new one with /new!"
        if update.callback_query:
            await safe_edit_text(update.callback_query, text, reply_markup=main_menu_keyboard())
        else:
            await update.message.reply_text(text, reply_markup=main_menu_keyboard())
        return

    text = "📜 **Select a Previous Chat to Resume:**\n━━━━━━━━━━━━━━━━━━━━━━"
    kb = threads_keyboard(sessions, page=0)
    if update.callback_query:
        await safe_edit_text(update.callback_query, text, reply_markup=kb, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")

async def stop_task_command(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Stop/interrupt active turn."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        return

    state = Config.load_state()
    active_thread = state.get("active_thread_id")
    if not active_thread:
        msg = "No active task running."
        if update.callback_query:
            await update.callback_query.answer(msg)
        else:
            await update.message.reply_text(msg)
        return

    try:
        app_server_client.interrupt_turn(active_thread)
        text = f"🛑 Sent interrupt signal to Codex session `{active_thread[:8]}`."
        if update.callback_query:
            await update.callback_query.answer("Task interrupted.")
            await update.callback_query.message.reply_text(text, parse_mode="Markdown")
        else:
            await update.message.reply_text(text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Failed to interrupt turn: {e}")
        if update.callback_query:
            await update.callback_query.answer(f"Error: {e}")
        else:
            await update.message.reply_text(f"❌ Failed to stop task: {e}")

async def execute_turn(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    app_server_client,
    thread_id: str,
    prompt: Optional[str] = None,
    image_path: Optional[str] = None
) -> None:
    """Execute a turn with real-time streaming output to Telegram."""
    chat_id = update.effective_chat.id
    bot: Bot = context.bot

    # Create stream tracking state
    stream_state = {
        "text": "",
        "last_edit": time.time(),
        "is_complete": False,
        "message_id": None,
        "chat_id": chat_id
    }
    active_streams[thread_id] = stream_state

    # Send initial placeholder message
    status_msg = await bot.send_message(
        chat_id=chat_id,
        text="✍️ _Codex is thinking..._",
        reply_markup=running_task_keyboard(thread_id),
        parse_mode="Markdown"
    )
    stream_state["message_id"] = status_msg.message_id

    # Periodic updater task
    async def periodic_updater():
        while not stream_state["is_complete"]:
            await asyncio.sleep(1.5)
            now = time.time()
            if stream_state["text"] and (now - stream_state["last_edit"] >= 1.5):
                text_to_show = stream_state["text"]
                # Truncate if exceeds Telegram message length
                if len(text_to_show) > 3800:
                    text_to_show = text_to_show[-3800:]
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=stream_state["message_id"],
                        text=text_to_show + "\n\n⏳ _Generating..._",
                        reply_markup=running_task_keyboard(thread_id)
                    )
                    stream_state["last_edit"] = now
                except BadRequest as bre:
                    # Message not modified or text too long
                    pass
                except Exception as e:
                    logger.debug(f"Update error: {e}")

    updater_task = asyncio.create_task(periodic_updater())

    try:
        active_proj = project_manager.get_active_project()
        state = Config.load_state()
        model = state.get("model", Config.DEFAULT_MODEL)

        app_server_client.start_turn(
            thread_id=thread_id,
            text_input=prompt,
            image_path=image_path,
            cwd=str(active_proj),
            model=model
        )

        # Wait for turn completion or timeout
        start_wait = time.time()
        while not stream_state["is_complete"] and (time.time() - start_wait < 600):
            await asyncio.sleep(0.5)

    except Exception as e:
        logger.error(f"Error starting turn: {e}")
        stream_state["text"] += f"\n\n❌ Error: {e}"
    finally:
        stream_state["is_complete"] = True
        updater_task.cancel()
        final_text = stream_state["text"].strip() or "✅ Task completed."
        
        # Split message if exceeds Telegram limit
        chunks = [final_text[i:i+3900] for i in range(0, len(final_text), 3900)]
        try:
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=stream_state["message_id"],
                text=chunks[0]
            )
            for c in chunks[1:]:
                await bot.send_message(chat_id=chat_id, text=c)
        except Exception:
            try:
                await bot.send_message(chat_id=chat_id, text=final_text[:3900])
            except Exception:
                pass
        active_streams.pop(thread_id, None)

async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Main text message router."""
    user = update.effective_user
    if not Config.is_user_allowed(user.id):
        return

    text = update.message.text.strip()

    # 1. Check if OAuth callback URL or code
    if await handle_oauth_callback_input(update, context, text):
        return

    # 2. Check if user is replying to a ToolRequestUserInput question
    if user.id in pending_user_inputs:
        req_id = pending_user_inputs.pop(user.id)
        try:
            app_server_client.respond_user_input(req_id, [text])
            await update.message.reply_text(f"✅ Submitted answer: _{text}_", parse_mode="Markdown")
            return
        except Exception as e:
            logger.error(f"Failed to submit answer: {e}")

    # 3. Regular chat / prompt to Codex
    state = Config.load_state()
    active_thread = state.get("active_thread_id")

    if not active_thread:
        # Automatically start a new thread if none is active
        active_proj = project_manager.get_active_project()
        model = state.get("model", Config.DEFAULT_MODEL)
        sandbox = state.get("sandbox", Config.DEFAULT_SANDBOX)
        approval = state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY)

        try:
            active_thread = app_server_client.start_thread(
                cwd=str(active_proj),
                model=model,
                sandbox=sandbox,
                approval_policy=approval
            )
            state["active_thread_id"] = active_thread
            Config.save_state(state)
        except Exception as e:
            await update.message.reply_text(f"❌ Failed to initialize chat: {e}")
            return

    await execute_turn(update, context, app_server_client, active_thread, prompt=text)

async def handle_photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Handle incoming photos from phone and attach as localImage to turn."""
    user = update.effective_user
    if not Config.is_user_allowed(user.id):
        return

    caption = update.message.caption or "Analyze this image"
    photos = update.message.photo
    if not photos:
        return

    # Download highest resolution photo
    photo = photos[-1]
    attach_dir = Path(BASE_DIR) / "data" / "attachments"
    attach_dir.mkdir(parents=True, exist_ok=True)
    file_path = attach_dir / f"photo_{int(time.time())}.jpg"

    status_msg = await update.message.reply_text("📥 Receiving image from phone...")
    try:
        tg_file = await context.bot.get_file(photo.file_id)
        await tg_file.download_to_drive(custom_path=str(file_path))
        await status_msg.edit_text("🖼️ Image received! Forwarding to Codex...")

        state = Config.load_state()
        active_thread = state.get("active_thread_id")
        if not active_thread:
            active_proj = project_manager.get_active_project()
            active_thread = app_server_client.start_thread(cwd=str(active_proj))
            state["active_thread_id"] = active_thread
            Config.save_state(state)

        await execute_turn(
            update,
            context,
            app_server_client,
            active_thread,
            prompt=caption,
            image_path=str(file_path)
        )
    except Exception as e:
        logger.error(f"Failed to process photo: {e}")
        await status_msg.edit_text(f"❌ Failed to process photo: {e}")

async def chat_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE, app_server_client) -> None:
    """Handle menu and chat callback queries."""
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "menu:main":
        await start_command(update, context)
        return

    if data == "menu:new_chat":
        await new_chat_command(update, context, app_server_client)
        return

    if data == "menu:resume_chat":
        await resume_chat_command(update, context, app_server_client)
        return

    if data.startswith("task:stop:"):
        await stop_task_command(update, context, app_server_client)
        return

    if data.startswith("thread:resume:"):
        t_id = data.split(":")[-1]
        state = Config.load_state()
        state["active_thread_id"] = t_id
        Config.save_state(state)
        try:
            app_server_client.resume_thread(t_id)
        except Exception:
            pass
        await safe_edit_text(
            query,
            f"✅ **Resumed Session!**\n\nSession ID: `{t_id}`\n\nYou can now continue chatting directly.",
            reply_markup=main_menu_keyboard(),
            parse_mode="Markdown"
        )
        return

    if data.startswith("threads:page:"):
        page = int(data.split(":")[-1])
        sessions = get_recent_sessions(limit=50)
        kb = threads_keyboard(sessions, page=page)
        await safe_edit_text(
            query,
            "📜 **Select a Previous Chat to Resume:**\n━━━━━━━━━━━━━━━━━━━━━━",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data == "menu:settings":
        state = Config.load_state()
        kb = settings_keyboard(
            state.get("model", Config.DEFAULT_MODEL),
            state.get("sandbox", Config.DEFAULT_SANDBOX),
            state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY)
        )
        await safe_edit_text(
            query,
            "⚙️ **Codex Bridge Settings**\n━━━━━━━━━━━━━━━━━━━━━━\nTap below to toggle options:",
            reply_markup=kb,
            parse_mode="Markdown"
        )
        return

    if data == "set:toggle_model":
        state = Config.load_state()
        models = ["gpt-4o", "o3-mini", "o1"]
        curr = state.get("model", "gpt-4o")
        nxt = models[(models.index(curr) + 1) % len(models)] if curr in models else "gpt-4o"
        state["model"] = nxt
        Config.save_state(state)
        kb = settings_keyboard(nxt, state.get("sandbox", Config.DEFAULT_SANDBOX), state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY))
        await safe_edit_markup(query, reply_markup=kb)
        return

    if data == "set:toggle_sandbox":
        state = Config.load_state()
        sandboxes = ["workspace-write", "read-only", "danger-full-access"]
        curr = state.get("sandbox", "workspace-write")
        nxt = sandboxes[(sandboxes.index(curr) + 1) % len(sandboxes)] if curr in sandboxes else "workspace-write"
        state["sandbox"] = nxt
        Config.save_state(state)
        kb = settings_keyboard(state.get("model", Config.DEFAULT_MODEL), nxt, state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY))
        await safe_edit_markup(query, reply_markup=kb)
        return

    if data == "set:toggle_approval":
        state = Config.load_state()
        curr = state.get("approval_policy", "on-request")
        nxt = "never" if curr == "on-request" else "on-request"
        state["approval_policy"] = nxt
        Config.save_state(state)
        kb = settings_keyboard(state.get("model", Config.DEFAULT_MODEL), state.get("sandbox", Config.DEFAULT_SANDBOX), nxt)
        await safe_edit_markup(query, reply_markup=kb)
        return
