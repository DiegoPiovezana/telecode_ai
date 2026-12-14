"""Caixa local opcional para pedidos do Codex. Nenhuma mensagem ou argumento de ferramenta."""

import hashlib
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from core.conversation_routes import project_key


def signal_path(project):
    return Path(os.environ["LOCALAPPDATA"]).resolve() / "TeleCodeAI" / "alerts" / project_key(project) / "events.sqlite"


def initialize(database):
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS lease(valid_until INTEGER NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS signals(
            turn_hash TEXT NOT NULL, kind TEXT NOT NULL, created INTEGER NOT NULL,
            PRIMARY KEY(turn_hash,kind))""")
        db.commit()


def read_signals(project, *, enabled=True):
    database = signal_path(project)
    if not database.is_file() or database.resolve() != database or database.stat().st_nlink != 1:
        return {}
    with closing(sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, timeout=0.3)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        now = int(time.time())
        db.execute("DELETE FROM lease")
        if enabled:
            db.execute("INSERT INTO lease VALUES (?)", (now + 75,))
            db.execute("DELETE FROM signals WHERE created NOT BETWEEN ? AND ?", (now - 120, now))
        else:
            db.execute("DELETE FROM signals")
        rows = db.execute("SELECT turn_hash,kind,created FROM signals ORDER BY created DESC, rowid DESC LIMIT 100").fetchall()
        db.commit()
    return {key: (kind, stamp) for key, kind, stamp in reversed(rows) if kind in ("approval", "question")}


def turn_key(turn):
    return hashlib.sha256(turn.encode()).hexdigest()
