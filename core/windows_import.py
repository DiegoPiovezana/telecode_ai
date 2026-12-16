"""Transferência local do modo Desktop. Nunca importe código nem variáveis do clone."""
import json
import ctypes
import hmac
import os
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from uuid import uuid4

from config import Config, DATA_DIR
from core.access_key import AccessGate, create_key
from core.account_manager import _protect
from core.conversation_routes import project_key
from core.telegram_settings import preferences
from core.usage_profiles import read_catalog, scope_for, registration_lock


def hint_path():
    return Path(os.environ["LOCALAPPDATA"]) / "TeleCodeAI" / "desktop-import.bin"


def local(path, *, file=False):
    if (not path.is_absolute() or len(path.drive) != 2 or path.resolve(strict=True) != path
            or (file and (not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 1048576))
            or (not file and not path.is_dir())):
        raise ValueError("Caminho inválido")
    return path


def remember(project, allow_input):
    """Somente localização e escopo, sem token nem prova de acesso."""
    gate = AccessGate()
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    project = local(project.resolve(strict=True))
    hint = hint_path()
    hint.parent.mkdir(parents=True, exist_ok=True)
    local(hint.parent)
    tmp = hint.with_suffix("." + uuid4().hex)
    try:
        with tmp.open("xb") as stream:
            stream.write(_protect(json.dumps(dict(Source=str(DATA_DIR.parent), Project=str(project),
                                                  Input=bool(allow_input), Scope=scope)).encode()))
        tmp.replace(hint)
    finally:
        tmp.unlink(missing_ok=True)


def token_from(root):
    local(root / "run.py", file=True)
    values = []
    for line in local(root / ".env", file=True).read_text(encoding="utf-8").splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "TELEGRAM_BOT_TOKEN":
            values.append(value.strip().strip('"').strip("'"))
    if len(values) != 1 or not re.fullmatch(r"\d{5,18}:[a-zA-Z0-9_-]{25,128}", values[0]):
        raise ValueError("Token inválido")
    return values[0]


def clean_legacy(root, dest=DATA_DIR, *, apply=False):
    """Valida o destino instalado sem importar nem executar o clone."""
    if dest == DATA_DIR and os.environ.get("TELECODEAI_INSTALLED") != "1":
        raise ValueError("Use o aplicativo Windows")
    root = local(root)
    source = local(root / "data")
    active = source / "access_key.json"
    marker = source / "access_key.json.migrating"
    profile = local(dest.parent / "profile.bin", file=True)
    target = local(dest, file=False) / active.name
    env = local(root / ".env", file=True)
    with registration_lock():
        sealed = profile.read_bytes()
        saved = json.loads(_protect(sealed, decrypt=True).decode("utf-8-sig"))
        if (saved.get("Migrated") is not True or source == dest or active.exists()
                or local(marker, file=True).read_bytes() != b'{"active":false,"migrated":true}'
                or not hmac.compare_digest(saved["Token"], Config.TELEGRAM_BOT_TOKEN)):
            raise ValueError("Migração não confirmada")
        owner, scope, _ = validate(target, Path(saved["Project"]), None, False)
        raw = env.read_bytes()
        token = token_from(root)
        lines = raw.splitlines(keepends=True)
        kept = [line for line in lines if line.partition(b"=")[0].strip() != b"TELEGRAM_BOT_TOKEN"]
        payload = b"".join(kept)
        if (not hmac.compare_digest(saved["Token"], token) or len(kept) + 1 != len(lines)
                or raw.count(token.encode()) != 1 or b"TELEGRAM_BOT_TOKEN" in payload
                or token.encode() in payload or not idle(source)):
            raise ValueError("Arquivo divergente")
        if not apply:
            return "VERIFIED"
        # ReplaceFileW preserva as permissões do arquivo de destino. Sem backup com chave.
        temp = root / (".telecode-" + uuid4().hex + ".tmp")
        create_key(temp)  # restringir a ACL antes de copiar as demais configurações
        try:
            with local(temp, file=True).open("wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if (local(env, file=True).read_bytes() != raw or active.exists()
                    or local(temp, file=True).read_bytes() != payload
                    or local(profile, file=True).read_bytes() != sealed
                    or validate(target, Path(saved["Project"]), scope, False)[0] != owner):
                raise ValueError("A configuração mudou")
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [ctypes.c_wchar_p] * 3 + [ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            replace.restype = ctypes.c_int
            if not replace(str(env), str(temp), None, 0, None, None):
                raise OSError("Falha na substituição")
            if env.read_bytes() != payload:
                raise OSError("Confira o arquivo local")
        finally:
            temp.unlink(missing_ok=True)
        return "CLEANED"


def idle(folder):
    path = folder / "desktop-queue.sqlite"
    if not path.exists():
        return True
    local(path, file=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        return (db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
                and not db.execute("SELECT 1 FROM pending LIMIT 1").fetchone())


def validate(path, project, expected, enabled):
    gate = AccessGate(local(path, file=True))
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    if expected is not None and scope != expected:
        raise ValueError("Pareamento alterado")
    entries = read_catalog(gate, owner, scope)
    preferences(gate, owner, scope)
    key = project_key(local(project))
    if enabled and not any(not item.get("archived") and isinstance(item.get("projects"), list) and key in item["projects"] for item in entries.values()):
        raise ValueError("Projeto sem permissão de envio")
    return owner, scope, len(entries)


def transfer(source, dest, profile, original):
    """Publicar o perfil por último. A origem desativada permite retomar após interrupção."""
    active = source / "access_key.json"
    parked = source / "access_key.json.migrating"
    target = dest / active.name
    final = dest.parent / "profile.bin"
    temp = dest.parent / ("import-" + uuid4().hex)
    stage = dest / ("import-" + uuid4().hex)
    if final.exists() or (target.exists() and (active.exists() or
            local(target, file=True).read_bytes() != original)):
        raise FileExistsError()
    encoded = json.dumps(profile, ensure_ascii=False).encode()
    sealed = _protect(encoded)
    if _protect(sealed, decrypt=True) != encoded:
        raise ValueError("Falha no cofre")
    try:
        with temp.open("xb") as out:
            out.write(sealed)
            out.flush()
            os.fsync(out.fileno())
        if not target.exists():
            create_key(stage)  # aplicar ACL do usuário antes de gravar o vínculo
            with stage.open("wb") as out:
                out.write(original)
                out.flush()
                os.fsync(out.fileno())
        if active.exists():
            active.rename(parked)
        try:
            if local(parked, file=True).read_bytes() != original:
                raise ValueError("Origem mudou")
            if stage.exists():
                stage.rename(target)
            if local(target, file=True).read_bytes() != original:
                raise ValueError("Transferência incompleta")
            temp.rename(final)
        except Exception:
            if target.exists() and not stage.exists() and local(target, file=True).read_bytes() == original:
                target.unlink()
            parked.rename(active)
            raise
    finally:
        temp.unlink(missing_ok=True)
        stage.unlink(missing_ok=True)
    try:
        # Impede que uma tarefa antiga volte a consumir o token após a troca.
        with parked.open("wb") as marker:
            marker.write(b'{"active":false,"migrated":true}')
            marker.flush()
            os.fsync(marker.fileno())
    except OSError:
        return "CLEANUP"
    return "IMPORTED"


async def migrate(req, bot_factory, confirm, acquire, release, dest=DATA_DIR):
    if dest == DATA_DIR and os.environ.get("TELECODEAI_INSTALLED") != "1":
        raise ValueError("Use o aplicativo Windows")
    root = local(Path(req["source"]))
    source = local(root / "data")
    project = local(Path(req["project"]))
    local(dest.parent)
    if local(dest) == source or (dest.parent / "profile.bin").exists():
        return "OCCUPIED"
    Config.TELEGRAM_BOT_TOKEN = token_from(root)
    if not acquire(root / "run.py"):
        return "DUPLICATE"
    try:
        with registration_lock():
            if not idle(source) or not idle(dest):
                return "BUSY"
            active = source / "access_key.json"
            parked = source / "access_key.json.migrating"
            if active.exists() and (parked.exists() or (dest / active.name).exists()):
                return "OCCUPIED"
            path = active if active.exists() else parked
            original = local(path, file=True).read_bytes()
            enabled = req.get("input") is True
            owner, scope, count = validate(path, project, req.get("scope"), enabled)
            async with bot_factory(Config.TELEGRAM_BOT_TOKEN) as bot:
                if (await bot.get_webhook_info()).url:
                    return "WEBHOOK"
                name = bot.username
                if not re.fullmatch(r"[A-Za-z0-9_]+", name):
                    return "INVALID"
            if not confirm(f"IMPORT|{name}|{owner}|{count}"):
                return "CANCEL"
            if (token_from(root) != Config.TELEGRAM_BOT_TOKEN or path.read_bytes() != original
                    or validate(path, project, scope, enabled) != (owner, scope, count)
                    or not idle(source) or not idle(dest)):
                return "CHANGED"
            return transfer(source, dest, dict(Token=Config.TELEGRAM_BOT_TOKEN, Name=name,
                            Project=str(project), Input=enabled, Auto=True, Hooks=False, Migrated=True), original)
    finally:
        release()
