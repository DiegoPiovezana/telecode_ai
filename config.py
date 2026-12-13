"""Configuração do Telegram Codex Bridge."""

import os
import json
from pathlib import Path
from typing import Dict, Any, List, Set, Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

ENV_FILE = BASE_DIR / ".env"

def load_env_file(path: Path) -> None:
    """Carrega variáveis de um arquivo .env."""
    if not path.is_file():
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k not in os.environ:
                    os.environ[k] = v

load_env_file(ENV_FILE)


def resolve_bot_codex_home(value: Optional[str] = None) -> Path:
    """Usa um perfil exclusivo do bot, independente do CODEX_HOME herdado."""
    value = value if value is not None else os.getenv("BOT_CODEX_HOME", "")
    path = Path(os.path.expandvars(value)).expanduser() if value.strip() else DATA_DIR / "codex-home"
    path = (path if path.is_absolute() else BASE_DIR / path).resolve()
    principal = (Path.home() / ".codex").resolve()
    if path == principal or principal in path.parents or path in principal.parents:
        raise ValueError("BOT_CODEX_HOME precisa ser separado do ambiente principal ~/.codex.")
    return path


BOT_CODEX_HOME = resolve_bot_codex_home()
BRIDGE_STATE_DIR = BOT_CODEX_HOME / "telegram-bridge"
STATE_FILE = BRIDGE_STATE_DIR / "bot_state.json"
ACCOUNTS_FILE = BRIDGE_STATE_DIR / "accounts.json"


class Config:
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

    # Usuário do Telegram (sem @). Acesso exclusivo ao proprietário.
    OWNER_TELEGRAM_USERNAME: str = os.getenv("OWNER_TELEGRAM_USERNAME", "").strip().lower().lstrip("@")

    # IDs permitidos no Telegram. Lista adicional opcional.
    _raw_users = os.getenv("ALLOWED_TELEGRAM_USERS", "").strip()
    ALLOWED_TELEGRAM_USERS: Set[int] = {
        int(u.strip()) for u in _raw_users.split(",") if u.strip().isdigit()
    }

    CODEX_HOME: Path = BOT_CODEX_HOME
    CODEX_AUTH_FILE: Path = CODEX_HOME / "auth.json"
    CODEX_BIN: str = os.getenv("BOT_CODEX_BIN", "codex").strip() or "codex"

    DEFAULT_PROJECT_DIR: Path = Path(os.getenv("DEFAULT_PROJECT_DIR", "C:\\DEV")).resolve()
    DEFAULT_MODEL: str = os.getenv("DEFAULT_MODEL", "gpt-6.1-sol")

    # Política fixa do bot, independente de valores antigos do ambiente ou estado.
    DEFAULT_SANDBOX: str = "danger-full-access"
    DEFAULT_APPROVAL_POLICY: str = "never"

    OAUTH_PORT: int = int(os.getenv("OAUTH_PORT", "1455"))
    OPENAI_OAUTH_CLIENT_ID: str = "app_EMoamEEZ73f0CkXaXp7hrann"

    @classmethod
    def load_state(cls) -> Dict[str, Any]:
        """Carrega o estado persistido do bot."""
        if STATE_FILE.is_file():
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    state = json.load(f)
                # Migração: garante os novos campos
                if "active_chats" not in state:
                    state["active_chats"] = {}
                if "owner_user_id" not in state:
                    state["owner_user_id"] = None
                state["sandbox"] = cls.DEFAULT_SANDBOX
                state["approval_policy"] = cls.DEFAULT_APPROVAL_POLICY
                return state
            except Exception:
                pass
        return {
            "owner_user_id": None,
            "authorized_users": list(cls.ALLOWED_TELEGRAM_USERS),
            "active_thread_id": None,
            "active_chats": {},  # thread_id -> {project_dir, name, model, last_msg}
            "active_project_dir": str(cls.DEFAULT_PROJECT_DIR if cls.DEFAULT_PROJECT_DIR.exists() else BASE_DIR),
            "model": cls.DEFAULT_MODEL,
            "sandbox": cls.DEFAULT_SANDBOX,
            "approval_policy": cls.DEFAULT_APPROVAL_POLICY,
            "known_projects": [str(cls.DEFAULT_PROJECT_DIR)] if cls.DEFAULT_PROJECT_DIR.exists() else [str(BASE_DIR)]
        }

    @classmethod
    def save_state(cls, state: Dict[str, Any]) -> None:
        """Salva o estado persistido do bot."""
        state["sandbox"] = cls.DEFAULT_SANDBOX
        state["approval_policy"] = cls.DEFAULT_APPROVAL_POLICY
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)

    @classmethod
    def is_user_allowed(cls, user_id: int, username: Optional[str] = None) -> bool:
        """Autoriza @akewin e vincula o ID do proprietário no primeiro acesso."""
        if (username or "").lower().lstrip("@") != "akewin":
            return False
        state = cls.load_state()
        owner = state.get("owner_user_id")
        if owner is not None and owner != user_id:
            return False
        if owner is None:
            state["owner_user_id"] = user_id
            state["authorized_users"] = [user_id]
            cls.save_state(state)
        return True

    @classmethod
    def get_owner_chat_id(cls) -> Optional[int]:
        """Obtém o ID do proprietário para notificações."""
        state = cls.load_state()
        owner = state.get("owner_user_id")
        if owner:
            return owner
        users = state.get("authorized_users", [])
        return users[0] if users else None

    @classmethod
    def add_allowed_user(cls, user_id: int) -> None:
        state = cls.load_state()
        users = set(state.get("authorized_users", []))
        users.add(user_id)
        state["authorized_users"] = list(users)
        cls.save_state(state)
