"""Entrypoint for Telegram Codex Bridge.

Usage:
    python run.py [--token YOUR_TELEGRAM_BOT_TOKEN]
"""

import sys
import os

# Ensure UTF-8 output on Windows console
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
import asyncio
import logging
from pathlib import Path
from config import Config, ENV_FILE
from core.codex_app_server import CodexAppServerClient
from bot.tg_bot import build_application, set_bot_commands

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger("tg_codex_bridge")

def prompt_for_token_if_missing() -> str:
    """Prompt user interactively if token is not configured."""
    token = Config.TELEGRAM_BOT_TOKEN
    if token:
        return token

    # Check CLI arguments
    for idx, arg in enumerate(sys.argv):
        if arg in ("--token", "-t") and idx + 1 < len(sys.argv):
            token = sys.argv[idx + 1].strip()
            break

    if token:
        return token

    print("\n" + "=" * 60)
    print("🤖 Telegram Codex Bridge - Setup")
    print("=" * 60)
    print("TELEGRAM_BOT_TOKEN was not found in environment or .env file.")
    print("To get a bot token:")
    print("1. Open Telegram and search for @BotFather")
    print("2. Send /newbot and follow instructions to name your bot")
    print("3. Copy the HTTP API token provided by BotFather")
    print("=" * 60)

    try:
        token = input("Enter your Telegram Bot Token: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nExiting.")
        sys.exit(1)

    if not token:
        print("Error: No bot token provided. Cannot start.")
        sys.exit(1)

    # Save to .env
    try:
        with open(ENV_FILE, "a", encoding="utf-8") as f:
            f.write(f"\nTELEGRAM_BOT_TOKEN={token}\n")
        print(f"Token saved to {ENV_FILE}")
    except Exception as e:
        print(f"Warning: Could not save token to .env: {e}")

    Config.TELEGRAM_BOT_TOKEN = token
    return token

def main():
    token = prompt_for_token_if_missing()

    logger.info("Initializing Codex App-Server...")
    app_server = CodexAppServerClient()
    try:
        app_server.start()
        logger.info("Codex App-Server started successfully.")
    except Exception as e:
        logger.warning(f"Could not connect to Codex App-Server immediately: {e}")
        logger.info("App-Server will auto-reconnect when turns are started.")

    logger.info("Building Telegram application...")
    app = build_application(token, app_server)

    async def post_init(application):
        await set_bot_commands(application.bot)
        bot_info = await application.bot.get_me()
        print("\n" + "=" * 60)
        print(f"🚀 Telegram Codex Bridge is RUNNING!")
        print(f"Bot Username: @{bot_info.username}")
        print(f"Bot Name:     {bot_info.first_name}")
        print("Open Telegram on your phone and send /start to begin chatting!")
        print("Press Ctrl+C to stop.")
        print("=" * 60 + "\n")

    app.post_init = post_init

    try:
        app.run_polling(drop_pending_updates=True)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutting down...")
    finally:
        app_server.stop()
        logger.info("Codex App-Server stopped. Goodbye!")

if __name__ == "__main__":
    main()
