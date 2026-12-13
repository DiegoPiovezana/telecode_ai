"""Chave local e autorização persistida do bot privado."""
import hmac
import hashlib
import json
import secrets
import time
import os
import subprocess
from pathlib import Path
from config import DATA_DIR

KEY_FILE = DATA_DIR / "access_key.json"
MAX_FAILURES = 5
LOCKOUT_SECONDS = 15 * 60


def create_key(path: Path = KEY_FILE) -> str:
    """Cria a chave uma única vez, sem sobrescrever."""
    key = secrets.token_urlsafe(48)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump({"key": key}, f)
    try:
        if os.name == "nt":
            user = subprocess.check_output(["whoami"], text=True, encoding="utf-8").strip()
            subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            path.chmod(0o600)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return key


class AccessGate:
    def __init__(self, path: Path = KEY_FILE, clock=time.monotonic):
        self.path, self.clock = path, clock
        self.failures = {}

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            key = data["key"]
            if data.get("active", True) is not True or not isinstance(key, str) or len(key) < 40 or not key.isascii():
                return None
            return data
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    @staticmethod
    def _proof(key, user_id):
        return hmac.new(key.encode("ascii"), f"tg-access:{user_id}".encode("ascii"), hashlib.sha256).hexdigest()

    def _save(self, data):
        # Grava no mesmo arquivo para preservar as permissões restritas do Windows.
        with self.path.open("r+", encoding="utf-8") as file:
            json.dump(data, file)
            file.truncate()

    def is_unlocked(self, user_id):
        data = self._read()
        if not data or data.get("authorized_user_id") != user_id:
            return False
        proof = data.get("authorization_proof")
        return isinstance(proof, str) and proof.isascii() and hmac.compare_digest(proof, self._proof(data["key"], user_id))

    def unlock(self, user_id, candidate):
        now = self.clock()
        failures, until = self.failures.get(user_id, (0, 0))
        if now < until:
            return False, "Muitas tentativas. Aguarde 15 minutos e tente novamente."
        if until:
            failures = 0
        data = self._read()
        key = data["key"] if data else None
        if key and candidate.isascii() and hmac.compare_digest(candidate, key):
            data["authorized_user_id"] = user_id
            data["authorization_proof"] = self._proof(key, user_id)
            try:
                self._save(data)
            except OSError:
                return False, "❌ Não foi possível salvar a autorização local."
            self.failures.pop(user_id, None)
            return True, "✅ Acesso liberado enquanto a chave estiver ativa. Use /start para abrir o menu."
        failures += 1
        self.failures[user_id] = (failures, now + LOCKOUT_SECONDS if failures >= MAX_FAILURES else 0)
        return False, "❌ Chave inválida ou indisponível."

    def lock(self, user_id):
        data = self._read()
        if data and data.get("authorized_user_id") == user_id:
            data.pop("authorized_user_id", None)
            data.pop("authorization_proof", None)
            self._save(data)
