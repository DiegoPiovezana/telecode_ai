"""Chave local e autorização persistida do bot privado."""
import hmac
import hashlib
import json
import secrets
import time
import os
import subprocess
from pathlib import Path
from config import Config, DATA_DIR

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

    @staticmethod
    def _pair_proof(key, user_id):
        bot = hashlib.sha256(Config.TELEGRAM_BOT_TOKEN.encode()).hexdigest()
        return hmac.new(key.encode("ascii"), f"local-pair:v1:{bot}:{user_id}".encode(), hashlib.sha256).hexdigest()

    def pair(self, user_id, *, desktop_identity=None):
        """Somente pelo console local. A autorização não depende do nome no Telegram."""
        if type(user_id) is not int or not 0 < user_id < 2**52 or not Config.TELEGRAM_BOT_TOKEN:
            raise ValueError("Confira o ID numérico e a configuração do bot.")
        if not self.path.exists():
            create_key(self.path)
        data = self._read()
        if not data:
            raise ValueError("O arquivo de acesso está inválido ou desativado.")
        if data.get("paired_user_id") not in (None, user_id):
            raise ValueError("Já existe outro proprietário. Revogue o pareamento no PC antes de trocar.")
        data.pop("desktop_accounts", None)
        data["paired_user_id"] = user_id
        data["pair_proof"] = self._pair_proof(data["key"], user_id)
        if desktop_identity:
            data["desktop_proof"] = self._desktop_proof(data, desktop_identity)
        else:
            data.pop("desktop_proof", None)
        self._save(data)

    def paired_user_id(self):
        data = self._read()
        if not data or not Config.TELEGRAM_BOT_TOKEN:
            return None
        user_id = data.get("paired_user_id")
        proof = data.get("pair_proof")
        if (type(user_id) is int and 0 < user_id < 2**52 and isinstance(proof, str)
                and proof.isascii() and hmac.compare_digest(proof, self._pair_proof(data["key"], user_id))):
            return user_id
        return None

    @staticmethod
    def _desktop_proof(data, identity):
        binding = f"desktop:v1:{data['pair_proof']}:{identity}"
        return hmac.new(data["key"].encode("ascii"), binding.encode(), hashlib.sha256).hexdigest()

    def allows_desktop(self, user_id, identity):
        data = self._read()
        if not data or not identity or not user_id or data.get("paired_user_id") != user_id:
            return False
        proof = data.get("desktop_proof")
        return (isinstance(proof, str) and proof.isascii()
                and data.get("pair_proof") == self._pair_proof(data["key"], user_id)
                and hmac.compare_digest(proof, self._desktop_proof(data, identity)))

    def _bound_data(self, user_id):
        data = self._read() or {}
        if (not user_id or data.get("paired_user_id") != user_id or not data.get("desktop_proof")
                or not Config.TELEGRAM_BOT_TOKEN
                or data.get("pair_proof") != self._pair_proof(data["key"], user_id)):
            raise ValueError("Pareie o Desktop no PC antes de autorizar contas.")
        return data

    @staticmethod
    def _account_proof(data, fingerprint):
        value = f"desktop-account:v1:{data['pair_proof']}:{data['desktop_proof']}:{fingerprint}"
        return hmac.new(data["key"].encode("ascii"), value.encode(), hashlib.sha256).hexdigest()

    def desktop_accounts(self, user_id, fingerprint):
        data = self._bound_data(user_id)
        proofs = data.get("desktop_accounts", [])
        tag = self._account_proof(data, fingerprint)
        return tuple(proofs), tag

    def register_account(self, user_id, fingerprint, legacy_identity, *, original_only=False):
        """Exclusivo do PC. Autorizações atreladas ao bot, proprietário, usuário ChatGPT e workspace."""
        data = self._bound_data(user_id)
        proofs = data.setdefault("desktop_accounts", [])
        tag = self._account_proof(data, fingerprint)
        if not proofs and not hmac.compare_digest(
                data["desktop_proof"], self._desktop_proof(data, legacy_identity)):
            raise ValueError("Selecione a conta original no Codex para validar o primeiro vínculo.")
        if original_only and proofs and proofs[0] != tag:
            raise ValueError("A conta selecionada não corresponde ao vínculo original.")
        if tag not in proofs:
            proofs.append(tag)
            self._save(data)
        return proofs.index(tag) + 1

    def unpair(self):
        data = self._read()
        if data:
            for key in ("paired_user_id", "pair_proof", "desktop_proof", "desktop_accounts", "authorized_user_id", "authorization_proof"):
                data.pop(key, None)
            self._save(data)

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
