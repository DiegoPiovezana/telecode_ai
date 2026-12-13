"""Rascunhos persistentes por conversa para envios multimodais completos."""

import asyncio
import uuid
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from config import Config, BASE_DIR

_locks = {}
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024


def _lock(user_id):
    return _locks.setdefault(user_id, asyncio.Lock())


def draft_keyboard(draft_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Enviar tudo", callback_data=f"draft:send:{draft_id}"),
         InlineKeyboardButton("🗑 Descartar", callback_data=f"draft:discard:{draft_id}")],
        [InlineKeyboardButton("🔄 Ver rascunho", callback_data=f"draft:show:{draft_id}"),
         InlineKeyboardButton("💬 Conversas", callback_data="menu:active_chats")],
    ])


def draft_text(draft, state):
    info = state.get("active_chats", {}).get(draft["thread_id"], {})
    lines = [f"📝 Rascunho · {info.get('name') or draft['thread_id'][:8]}",
             "Adicione texto, fotos e áudios. Envie tudo junto quando terminar."]
    for index, part in enumerate(draft["parts"], 1):
        label = {"text": "💬", "localImage": "🖼", "localAudio": "🎙", "document": "📄"}.get(part["kind"], "📎")
        preview = part.get("text") or part.get("name") or part["kind"]
        status = " · recebendo…" if part.get("pending") else ""
        lines.append(f"{index}. {label} {preview[:180]}{status}")
    return "\n\n".join(lines)[:3900]


async def stage_message(update, context, client, text=None, media=None, kind="text", suffix=""):
    from bot.handlers.chat_handlers import project_manager, _save_chat_info
    user_id = update.effective_user.id
    if media and (media.file_size or 0) > MAX_ATTACHMENT_BYTES:
        await update.message.reply_text("O limite por anexo é 20 MB. Envie um arquivo menor.")
        return
    # Reserva o item antes de baixar para incluir anexos ainda chegando.
    async with _lock(user_id):
        state = Config.load_state()
        tid = state.get("active_thread_id")
        if not tid:
            project = project_manager.get_active_project()
            tid = await asyncio.to_thread(client.start_thread, cwd=str(project), model=state.get("model", Config.DEFAULT_MODEL),
                                          sandbox=state.get("sandbox", Config.DEFAULT_SANDBOX), approval_policy=state.get("approval_policy", Config.DEFAULT_APPROVAL_POLICY))
            state = Config.load_state()
            state["active_thread_id"] = tid
            _save_chat_info(state, tid, name=(text or update.message.caption or "Nova conversa")[:80], project_dir=str(project), project_name=project.name)
        drafts = state.setdefault("drafts", {})
        did = next((key for key, value in drafts.items() if value["thread_id"] == tid and value["user_id"] == user_id), None)
        if did is None:
            did = uuid.uuid4().hex[:12]
            drafts[did] = {"user_id": user_id, "thread_id": tid, "parts": []}
        part_id = uuid.uuid4().hex
        part = {"id": part_id, "kind": kind, "pending": bool(media)}
        if media:
            part["name"] = Path((getattr(media, "file_name", None) or kind + suffix).replace("\\", "/")).name
        else:
            part["text"] = text
        drafts[did]["parts"].append(part)
        if media and update.message.caption:
            drafts[did]["parts"].append({"kind": "text", "text": update.message.caption})
        Config.save_state(state)
    if media:
        directory = BASE_DIR / "data" / "attachments"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (part_id + suffix)
        try:
            tg_file = await context.bot.get_file(media.file_id)
            await tg_file.download_to_drive(custom_path=str(path))
            async with _lock(user_id):
                state = Config.load_state()
                draft = state.get("drafts", {}).get(did)
                if not draft:
                    path.unlink(missing_ok=True)
                    return
                saved = next(p for p in draft["parts"] if p.get("id") == part_id)
                saved.update(path=str(path), pending=False)
                Config.save_state(state)
        except Exception:
            async with _lock(user_id):
                state = Config.load_state()
                draft = state.get("drafts", {}).get(did)
                if draft:
                    draft["parts"] = [p for p in draft["parts"] if p.get("id") != part_id]
                    Config.save_state(state)
            await update.message.reply_text("Não foi possível receber o anexo. Reenvie-o; os outros itens estão no rascunho.")
            return
    state = Config.load_state()
    draft = state.get("drafts", {}).get(did)
    if draft:
        await update.message.reply_text(draft_text(draft, state), reply_markup=draft_keyboard(did))


def draft_inputs(draft):
    inputs = []
    for part in draft["parts"]:
        kind = part["kind"]
        if part.get("pending"):
            raise ValueError("Um anexo ainda está chegando. Aguarde e toque em Enviar tudo novamente.")
        if kind == "text":
            inputs.append({"type": "text", "text": part["text"]})
        elif kind in ("localImage", "localAudio"):
            if not Path(part["path"]).is_file():
                raise ValueError("Um anexo não está mais disponível. Descarte o rascunho e reenvie.")
            inputs.append({"type": kind, "path": part["path"]})
        elif kind == "document":
            inputs.append({"type": "text", "text": f"Arquivo anexado disponível em: {part['path']}"})
    if not inputs:
        raise ValueError("Rascunho vazio. Adicione uma mensagem ou anexo.")
    return inputs


def restore_inputs(thread_id, user_id, inputs=None, prompt=None, image_path=None):
    """Preserva envios rejeitados para tentar novamente, separados dos novos rascunhos."""
    items = list(inputs or [])
    if prompt:
        items.insert(0, {"type": "text", "text": prompt})
    if image_path:
        items.append({"type": "localImage", "path": image_path})
    if not items:
        return
    state = Config.load_state()
    drafts = state.setdefault("drafts", {})
    existing = next((draft for draft in drafts.values() if draft["user_id"] == user_id and draft["thread_id"] == thread_id), None)
    parts = [dict(kind=item["type"], **{key: value for key, value in item.items() if key != "type"}) for item in items]
    if existing:
        existing["parts"][0:0] = parts
    else:
        drafts[uuid.uuid4().hex[:12]] = {"thread_id": thread_id, "user_id": user_id, "parts": parts}
    Config.save_state(state)


async def composer_callback(update, context, client):
    from bot.handlers.chat_handlers import _check_auth, safe_edit_text, active_streams, pending_actions, execute_turn
    from bot.keyboards import queue_action_keyboard
    query = update.callback_query
    await query.answer()
    if not _check_auth(update.effective_user):
        return
    _, action, did = query.data.split(":")
    user_id = update.effective_user.id
    async with _lock(user_id):
        state = Config.load_state()
        draft = state.get("drafts", {}).get(did)
        if not draft or draft["user_id"] != user_id:
            await safe_edit_text(query, "Este rascunho já foi enviado ou descartado.", parse_mode=None)
            return
        if action == "show":
            await safe_edit_text(query, draft_text(draft, state), reply_markup=draft_keyboard(did), parse_mode=None)
            return
        if action == "discard":
            del state["drafts"][did]
            Config.save_state(state)
            await safe_edit_text(query, "🗑 Rascunho descartado.", parse_mode=None)
            return
        if action != "send":
            return
        from bot.handlers.auth_handlers import account_change_in_progress
        if account_change_in_progress:
            await safe_edit_text(query, "⏳ Ativando uma conta. Aguarde e toque em Enviar tudo novamente.",
                                 reply_markup=draft_keyboard(did), parse_mode=None)
            return
        try:
            inputs = draft_inputs(draft)
        except ValueError as exc:
            await safe_edit_text(query, str(exc), reply_markup=draft_keyboard(did), parse_mode=None)
            return
        tid = draft["thread_id"]
        # Transfere antes de aguardar a execução para impedir envios duplicados.
        del state["drafts"][did]
        Config.save_state(state)
        if tid in active_streams:
            pending_actions[did] = {"thread_id": tid, "inputs": inputs, "prompt": None}
            await safe_edit_text(query, "A conversa está trabalhando. Escolha como enviar o conjunto completo:", reply_markup=queue_action_keyboard(did), parse_mode=None)
            return
    await safe_edit_text(query, "🚀 Conjunto enviado para a conversa " + tid[:8], parse_mode=None)
    await execute_turn(update, context, client, tid, inputs=inputs)


async def send_command(update, context, client):
    """Exibe o rascunho atual, inclusive após reconexão ou troca de conversa."""
    from bot.handlers.chat_handlers import _check_auth
    if not _check_auth(update.effective_user):
        return
    state = Config.load_state()
    draft = next(((key, value) for key, value in state.get("drafts", {}).items()
                  if value["thread_id"] == state.get("active_thread_id") and value["user_id"] == update.effective_user.id), None)
    if draft:
        await update.message.reply_text(draft_text(draft[1], state), reply_markup=draft_keyboard(draft[0]))
    else:
        await update.message.reply_text("Envie texto, fotos ou áudios para montar um rascunho. Depois toque em Enviar tudo.")
