"""Inicialização do Telegram Codex Bridge.

Uso:
    python run.py [--token SEU_TOKEN_DO_BOT]
"""

import sys
import os
import hashlib
import ctypes

# Usa UTF-8 no console do Windows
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
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("tg_codex_bridge")
_single_instance_handle = None


def acquire_single_instance() -> bool:
    """Impede instâncias duplicadas do mesmo projeto no Windows."""
    global _single_instance_handle
    if os.name != "nt":
        return True

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel32.CloseHandle.restype = ctypes.c_int

    project_path = str(Path(__file__).resolve()).casefold()
    project_id = hashlib.sha256(project_path.encode("utf-8")).hexdigest()[:24]
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, f"Local\\TelegramCodexBridge-{project_id}")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False

    _single_instance_handle = handle
    return True


def release_single_instance() -> None:
    global _single_instance_handle
    if _single_instance_handle:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        kernel32.CloseHandle.restype = ctypes.c_int
        kernel32.CloseHandle(_single_instance_handle)
        _single_instance_handle = None

def prompt_for_token_if_missing() -> str:
    """Solicita o token quando ele não estiver configurado."""
    token = Config.TELEGRAM_BOT_TOKEN
    if token:
        return token

    # Verifica argumentos da linha de comando
    for idx, arg in enumerate(sys.argv):
        if arg in ("--token", "-t") and idx + 1 < len(sys.argv):
            token = sys.argv[idx + 1].strip()
            break

    if token:
        return token

    print("\n" + "=" * 60)
    print("🤖 Telegram Codex Bridge — Configuração")
    print("=" * 60)
    print("Configure TELEGRAM_BOT_TOKEN no ambiente ou no .env.")
    print("Para criar seu bot:")
    print("1. Abra @BotFather no Telegram.")
    print("2. Envie /newbot e siga as instruções.")
    print("3. Copie o token fornecido.")
    print("=" * 60)

    try:
        token = input("Token do bot: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nEncerrando.")
        sys.exit(1)

    if not token:
        print("Token ausente. Não foi possível iniciar.")
        sys.exit(1)

    # Salva no .env
    try:
        with open(ENV_FILE, "a", encoding="utf-8") as f:
            f.write(f"\nTELEGRAM_BOT_TOKEN={token}\n")
        print(f"Token salvo em {ENV_FILE}")
    except Exception as e:
        print(f"Não foi possível salvar o token no .env: {e}")

    Config.TELEGRAM_BOT_TOKEN = token
    return token

def _run_application():
    token = prompt_for_token_if_missing()

    logger.info("Iniciando o servidor do Codex...")
    logger.info("Ambiente Codex do bot: %s", Config.CODEX_HOME)
    logger.info("Política do bot: sandbox=%s aprovações=%s", Config.DEFAULT_SANDBOX, Config.DEFAULT_APPROVAL_POLICY)
    app_server = CodexAppServerClient(codex_home=Config.CODEX_HOME)
    try:
        app_server.start()
        logger.info("Servidor do Codex iniciado.")
    except Exception as e:
        logger.warning(f"Servidor do Codex indisponível: {e}")
        logger.info("A conexão será refeita ao iniciar uma conversa.")

    logger.info("Preparando o bot do Telegram...")
    app = build_application(token, app_server)

    async def post_init(application):
        await set_bot_commands(application.bot)
        bot_info = await application.bot.get_me()
        print("\n" + "=" * 60)
        print(f"🚀 Telegram Codex Bridge em execução!")
        print(f"Usuário: @{bot_info.username}")
        print(f"Nome: {bot_info.first_name}")
        print("Envie /start ao bot no Telegram.")
        print("Pressione Ctrl+C para encerrar.")
        print("=" * 60 + "\n")

    app.post_init = post_init

    async def post_shutdown(application):
        from bot.handlers.auth_handlers import account_manager
        await asyncio.to_thread(account_manager.cancel_pending_login)

    app.post_shutdown = post_shutdown

    try:
        app.run_polling(drop_pending_updates=True)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Encerrando...")
    finally:
        app_server.stop()
        logger.info("Servidor do Codex encerrado.")


def main():
    if not acquire_single_instance():
        print("Telegram Codex Bridge já está em execução. Nenhuma nova instância foi iniciada.")
        return
    try:
        _run_application()
    finally:
        release_single_instance()

if __name__ == "__main__":
    main()
