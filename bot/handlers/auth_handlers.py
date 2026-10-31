"""Authentication and Account Switching Handlers."""

import logging
from telegram import Update
from telegram.ext import ContextTypes
from config import Config
from core.account_manager import AccountManager
from bot.keyboards import accounts_keyboard, main_menu_keyboard, path_hash

logger = logging.getLogger(__name__)

account_manager = AccountManager()
# In-memory mapping from path_hash(email) -> email
account_hash_map = {}

def get_email_by_hash(h: str) -> str:
    for acc in account_manager.list_accounts():
        em = acc.get("email", "")
        if path_hash(em) == h:
            return em
    return account_hash_map.get(h, "")

async def login_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start login flow and send authorize URLs to the user."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        await update.message.reply_text("⛔ Unauthorized user.")
        return

    msg = await update.message.reply_text("⏳ Initiating Codex login listener...")
    try:
        login_info = account_manager.start_login_flow()
        auth_url = login_info["auth_url"]
        desktop_url = login_info["desktop_url"]
        
        reply_text = (
            "🔐 **Codex Login & Account Switch**\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Open one of the links below in your browser/phone to authenticate:\n\n"
            f"📱 **ChatGPT Auth Portal**:\n{desktop_url}\n\n"
            f"🔗 **Direct OpenAI OAuth**:\n{auth_url}\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "📌 **Instructions for Phone:**\n"
            "1. Tap the link and sign in to OpenAI / ChatGPT.\n"
            "2. When redirected, your phone will try to open `http://127.0.0.1:1455/auth/callback?code=...` (which fails on phone).\n"
            "3. **Copy the entire redirect URL** from your phone browser address bar (or just the code) and **paste it right here in this chat**!\n"
            "4. I will complete the login on your machine, save the account in your vault, and make it active without affecting any chats!"
        )
        await msg.edit_text(reply_text, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Login initiation failed: {e}")
        await msg.edit_text(f"❌ Failed to start login: {e}")

async def accounts_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List saved accounts with switch buttons."""
    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        await update.message.reply_text("⛔ Unauthorized user.")
        return

    accounts = account_manager.list_accounts()
    active = account_manager.get_active_account()
    active_email = active.get("email") if active else None

    # Update hash map
    for acc in accounts:
        em = acc.get("email", "")
        account_hash_map[path_hash(em)] = em

    text = (
        "👤 **Codex Account Manager**\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Active Account: `{active_email or 'None (Not Logged In)'}`\n\n"
        "Tap an account below to **switch instantly** (your chats and tasks remain intact), "
        "or tap **Add / Login Account** to connect another one:"
    )
    kb = accounts_keyboard(accounts, active_email)
    
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=kb, parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode="Markdown")

async def handle_oauth_callback_input(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    """Check if user message is an OAuth callback and process it."""
    # Detect callback patterns
    is_callback = (
        "127.0.0.1:1455" in text or
        "code=ac_" in text or
        text.startswith("ac_") or
        "auth/callback" in text
    )
    if not is_callback:
        return False

    user_id = update.effective_user.id
    if not Config.is_user_allowed(user_id):
        return False

    status_msg = await update.message.reply_text("🔄 Processing OAuth callback on local machine...")
    try:
        res = account_manager.process_callback(text)
        email = res.get("email")
        name = res.get("name")
        await status_msg.edit_text(
            f"✅ **Authentication Successful!**\n\n"
            f"👤 Logged in as: `{email}`\n"
            f"🏷️ User: {name}\n\n"
            f"Account has been securely saved to your multi-account vault. "
            f"You can now continue your chats and switch accounts anytime using /accounts!",
            parse_mode="Markdown"
        )
        return True
    except Exception as e:
        logger.error(f"Callback processing error: {e}")
        await status_msg.edit_text(f"❌ OAuth callback error: {e}\n\nPlease try /login again.")
        return True

async def account_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle account switch and login button clicks."""
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "acc:login":
        await login_command(update, context)
        return

    if data.startswith("acc:switch:"):
        h = data.split(":")[-1]
        email = get_email_by_hash(h)
        if not email:
            await query.edit_message_text("❌ Account not found in vault.")
            return

        try:
            res = account_manager.switch_account(email)
            await query.edit_message_text(
                f"✅ **Account Switched!**\n\n"
                f"Active Account: `{res['email']}`\n\n"
                f"All your previous chats, tasks, and history are completely preserved. "
                f"Codex is now using this account's quotas.",
                reply_markup=main_menu_keyboard(),
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"Failed to switch account: {e}")
            await query.edit_message_text(f"❌ Failed to switch account: {e}")
