"""Entrada opcional do Codex. Executar isoladamente, sem importar o bot ou o ambiente dele."""

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

QUESTIONS = ("request_user_input", "request_user_input_async", "ask_user_question", "AskUserQuestion")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def observe(event, key, database):
    if not re.fullmatch("[a-f0-9]{64}", key) or not event.get("cwd") or event.get("agent_id"):
        return
    cwd = Path(event["cwd"])
    if not cwd.is_absolute() or digest(os.path.normcase(str(cwd.resolve(strict=True)))) != key:
        return
    method = event.get("hook_event_name")
    if method == "PermissionRequest":
        kind = "approval"
    elif method == "PreToolUse" and event.get("tool_name") in QUESTIONS:
        kind = "question"
    else:
        return
    turn = event.get("turn_id")
    if not isinstance(turn, str) or not re.fullmatch("[A-Za-z0-9_-]{1,128}", turn):
        return
    if database.resolve(strict=True) != database or database.stat().st_nlink != 1:
        return
    with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=0.2)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        now = int(time.time())
        db.execute("""INSERT OR REPLACE INTO signals(turn_hash,kind,created)
                      SELECT ?,?,? WHERE EXISTS(SELECT 1 FROM lease WHERE valid_until BETWEEN ? AND ?)""",
                   (digest(turn), kind, now, now, now + 90))
        db.commit()


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(1048577)
        if len(raw) <= 1048576:
            observe(json.loads(raw), sys.argv[1], Path(__file__).with_name("events.sqlite"))
    except Exception:
        pass  # Nenhuma saída, decisão ou mudança no fluxo do Codex.
