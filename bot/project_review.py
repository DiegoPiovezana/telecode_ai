"""Revisão privada vinculada a uma mensagem, conta e execução."""
import asyncio
import secrets
import time
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from core import security
from core.desktop import check_visible


def reviewer(context, title):
    async def ask(run, preview):
        data = context.bot_data
        nonce = secrets.token_hex(16)
        names = [run.root.name, run.route.title, title or run.view.thread_id[:8]]
        header = "\n".join(escape(check_visible(" ".join(name.split()))[:85]) for name in names)
        prompt = ("🛠 <b>Revisar edição única</b>\n\n" + header +
                  "\n\n<pre>" + escape(preview) + "</pre>\n\n"
                  "Aprovar grava esta alteração no PC. Expira em 90 segundos.")
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(label, callback_data=f"review:{nonce}:{action}")
            for label, action in (("✅ Aprovar uma vez", "yes"), ("❌ Recusar", "no"))]])
        await run.guard()
        msg = await context.bot.send_message(chat_id=run.owner, text=prompt, parse_mode="HTML",
                                             reply_markup=keyboard, protect_content=True)
        future = asyncio.get_running_loop().create_future()
        pending = data.setdefault("project_reviews", {})
        pending[nonce] = run, msg.message_id, time.monotonic()+90, future
        try:
            return await asyncio.wait_for(future, 90)
        finally:
            pending.pop(nonce, None)
            try:
                await asyncio.wait_for(msg.edit_reply_markup(reply_markup=None), 3)
            except Exception:
                pass
    async def local(run, op):
        await run.guard()
        action = "um commit" if op == "commit" else "uma verificação"
        await context.bot.send_message(chat_id=run.owner, protect_content=True,
            text=f"🖥 Aprovação no PC\n\nO Codex solicitou {action} em {check_visible(run.root.name)}. "
                 "Confira o comando na janela do Windows. Expira em 90 segundos.")

    ask.local = local
    return ask


async def decide(update, context):
    query = update.callback_query
    _, key, action = query.data.split(":")
    pending = context.bot_data.get("project_reviews", {})
    entry = pending.get(key)
    if entry:
        run, mid, expires, future = entry
        if (update.effective_chat.type == "private" and update.effective_chat.id == run.owner
                and update.effective_user.id == run.owner and query.message.message_id == mid
                and query.message.from_user.id == context.bot.id and not future.done()
                and time.monotonic() < expires and not security.policy.expired()):
            pending.pop(key)
            future.set_result(action == "yes")
            await query.answer("Autorização recebida. Conferindo arquivo…" if action == "yes" else "Recusado.")
            return
    await query.answer("Pedido expirado ou inválido.")
