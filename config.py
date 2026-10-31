"""Configuration module for Telegram Codex Bridge."""

import os
import json
from pathlib import Path
from typing import Dict, Any, List, Set, Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

STATE_FILE = DATA_DIR / "bot_state.json"
ACCOUNTS_FILE = DATA_DIR / "accounts.json"
ENV_FILE = BASE_DIR / ".env"

def load_env_file(path: Path) -> None:
    """Simple parser for .env files."""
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

class Config:
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    
    # Allowed Telegram user IDs (integers). If empty, first user to pair becomes owner.
    _raw_users = os.getenv("ALLOWED_TELEGRAM_USERS", "").strip()
    ALLOWED_TELEGRAM_USERS: Set[int] = {
        int(u.strip()) for u in _raw_users.split(",") if u.strip().isdigit()
    }
    
    CODEX_HOME: Path = Path(os.getenv("CODEX_HOME", Path.home() / ".codex")).resolve()
    CODEX_AUTH_FILE: Path = CODEX_HOME / "auth.json"
    
    DEFAULT_PROJECT_DIR: Path = Path(os.getenv("DEFAULT_PROJECT_DIR", "C:\\DEV")).resolve()
    DEFAULT_MODEL: str = os.getenv("DEFAULT_MODEL", "gpt-4o")
    
    # Sandbox mode: read-only, workspace-write, danger-full-access
    DEFAULT_SANDBOX: str = os.getenv("DEFAULT_SANDBOX", "workspace-write")
    
    # Approval policy: on-request, never
    DEFAULT_APPROVAL_POLICY: str = os.getenv("DEFAULT_APPROVAL_POLICY", "on-request")
    
    OAUTH_PORT: int = int(os.getenv("OAUTH_PORT", "1455"))
    OPENAI_OAUTH_CLIENT_ID: str = "app_EMoamEEZ73f0CkXaXp7hrann"

    @classmethod
    def load_state(cls) -> Dict[str, Any]:
        """Load persistent bot state."""
        if STATE_FILE.is_file():
            try:
                with open(STATE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "authorized_users": list(cls.ALLOWED_TELEGRAM_USERS),
            "active_thread_id": None,
            "active_project_dir": str(cls.DEFAULT_PROJECT_DIR if cls.DEFAULT_PROJECT_DIR.exists() else BASE_DIR),
            "model": cls.DEFAULT_MODEL,
            "sandbox": cls.DEFAULT_SANDBOX,
            "approval_policy": cls.DEFAULT_APPROVAL_POLICY,
            "known_projects": [str(cls.DEFAULT_PROJECT_DIR)] if cls.DEFAULT_PROJECT_DIR.exists() else [str(BASE_DIR)]
        }

    @classmethod
    def save_state(cls, state: Dict[str, Any]) -> None:
        """Save persistent bot state."""
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)

    @classmethod
    def is_user_allowed(cls, user_id: int) -> bool:
        """Check if user is allowed.
        If ALLOWED_TELEGRAM_USERS is set in .env, enforce it.
        Otherwise, auto-authorize the interacting user.
        """
        if cls.ALLOWED_TELEGRAM_USERS:
            return user_id in cls.ALLOWED_TELEGRAM_USERS
        
        state = cls.load_state()
        allowed = set(state.get("authorized_users", []))
        allowed.discard(999888777)
        if user_id not in allowed:
            allowed.add(user_id)
            state["authorized_users"] = list(allowed)
            cls.save_state(state)
        return True

    @classmethod
    def add_allowed_user(cls, user_id: int) -> None:
        state = cls.load_state()
        users = set(state.get("authorized_users", []))
        users.add(user_id)
        state["authorized_users"] = list(users)
        cls.save_state(state)
