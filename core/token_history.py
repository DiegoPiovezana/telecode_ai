"""Estatística local do projeto. Não persistir títulos, caminhos ou textos das sessões."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time

from core.consumption import record
from core.conversation_release import _file_id
from core.conversation_routes import project_key
from core.desktop import check_visible
from core.desktop_alerts import _uri
from core.desktop_events import MAX_LINE
from core.desktop_rpc import DesktopError, canonical_id
from core.telegram_settings import names
from core.usage_profiles import list_accounts, verify_scope

DAYS = 14
WINDOW = DAYS * 86400
UNKNOWN = "Sem atribuição"
FIELDS = ("total_tokens", "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def note_turn(gate, owner, route, tid, turn):
    # A rota foi autenticada antes e depois do turno. Nunca deduzir pelo criador do chat.
    try:
        now = int(time.time())
        with record(gate, owner, route.scope, route.tag, now) as state:
            state.setdefault("turns", {})[digest(tid + "/" + turn)] = now
    except Exception as exc:
        logging.getLogger(__name__).warning("Turno sem atribuição local (%s)", type(exc).__name__)


def indexed(home, project, since):
    with closing(sqlite3.connect(_uri(home, "state_5.sqlite"), uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        return db.execute("""
            SELECT id, name, creator_user_id, creator_account_id, rollout_path, created_at
            FROM threads t WHERE cwd COLLATE NOCASE IN (?, ?) AND updated_at >= ?
            AND source IN ('cli','vscode') AND model_provider='openai'
            AND archived=0 AND attached_thread_parent_id IS NULL AND agent_role IS NULL
            AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges WHERE child_thread_id=t.id)
            ORDER BY updated_at DESC
        """, (str(project), "\\\\?\\" + str(project), since)).fetchall()


def label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,48}", value) else "N/D"


def counts(obj):
    if not isinstance(obj, dict):
        return None
    values = [obj.get(k, 0) for k in FIELDS]
    if all(type(n) is int and 0 <= n < 10**15 for n in values) and values[0]:
        return values


def consume(state, row, tid, floor, now, buckets, anonymous=False):
    body = row.get("payload")
    if not isinstance(body, dict):
        return
    kind = body.get("type") if row.get("type") == "event_msg" else row.get("type")
    if kind in ("task_started", "turn_started", "turn_context"):
        turn = body.get("turn_id")
        key = digest(tid + "/" + turn) if not anonymous and isinstance(turn, str) and turn else ""
        if key != state.get("turn") or (anonymous and kind != "turn_context"):
            state.update(turn=key, model="N/D", effort="N/D")
        if kind == "turn_context":
            state.update(model=label(body.get("model")), effort=label(body.get("effort")))
        return
    if kind != "token_count" or not isinstance(body.get("info"), dict):
        return
    info = body["info"]
    total = counts(info.get("total_token_usage"))
    if not total:
        return
    previous = state.get("total")
    if previous == total:
        return
    state["total"] = total
    # Contadores cumulativos podem ser repetidos ou reiniciados na compactação.
    if previous and total[0] > previous[0]:
        delta = [max(0, x-y) for x, y in zip(total, previous)]
    else:
        delta = counts(info.get("last_token_usage"))
        if not delta or delta[0] > total[0]:
            state["gap"] = True
            return
    stamp = int(datetime.fromisoformat(row["timestamp"]).timestamp())
    if floor <= stamp <= now and stamp // 3600 * 3600 >= now - WINDOW:
        key = (stamp // 3600 * 3600, state.get("turn", ""), state.get("model", "N/D"), state.get("effort", "N/D"))
        for i, value in enumerate(delta):
            buckets[key][i] += value


def scan(home, tid, path, saved, floor, now, budget, anonymous_project=None):
    root = home / "sessions"
    p = Path(path)
    # Alguns rollouts do índice têm um segundo UUID após o ID da conversa.
    suffix = p.stem.rpartition("-" + str(tid))
    if (not canonical_id(tid) or not p.is_absolute() or not p.name.startswith("rollout-")
            or p.suffix != ".jsonl" or not suffix[1]
            or (suffix[2] and not (suffix[2].startswith("_") and canonical_id(suffix[2][1:])))
            or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(p.parts[-4:-1]))):
        raise ValueError()
    target = root.joinpath(*p.parts[-4:])
    if target.resolve(strict=True) != target or not target.samefile(p):
        raise ValueError()
    ident = _file_id(target.lstat())
    identity = list(ident[:2])
    with target.open("rb", buffering=(16 if saved else 512) * 1024) as stream:
        if list(_file_id(os.fstat(stream.fileno()))[:2]) != identity:
            raise ValueError()
        first = stream.readline(MAX_LINE + 1)
        if not first.endswith(b"\n"):
            raise ValueError()
        meta = json.loads(first)
        details = meta.get("payload", {})
        if (meta.get("type") != "session_meta" or details.get("id") != tid or details.get("agent_role")
                or details.get("thread_source") not in (None, "user")):
            raise ValueError()
        if anonymous_project is not None:
            cwd = Path(str(details.get("cwd", "")).removeprefix("\\\\?\\"))
            if (not cwd.is_absolute() or cwd.drive.casefold() != anonymous_project.drive.casefold()
                    or (cwd != anonymous_project and cwd.resolve(strict=True) != anonymous_project)):
                raise ValueError()
        state = dict(saved)
        offset = state.get("offset", 0)
        stream.seek(max(0, offset - 256))
        if (identity != state.get("id") or not len(first) <= offset <= ident[2]
                or hashlib.sha256(stream.read(min(offset, 256))).hexdigest() != state.get("tail")):
            state = {"id": identity}
            offset = len(first)
        buckets = defaultdict(lambda: [0] * len(FIELDS))
        for hour, turn, model, effort, values in state.get("rows", []):
            if hour >= now - WINDOW:
                buckets[hour, turn, model, effort] = values[:]
        stream.seek(offset)
        stop = min(ident[2], offset + budget)
        while stream.tell() < stop:
            line = stream.readline(MAX_LINE + 1)
            if not line.endswith(b"\n"):
                if len(line) > MAX_LINE:
                    state["discard"] = True
                    offset = stream.tell()
                    continue
                break
            offset = stream.tell()
            if state.pop("discard", False):
                continue
            if not any(k in line[:180] for k in (b'"turn_context"', b'"task_started"', b'"turn_started"', b'"token_count"')):
                continue
            try:
                consume(state, json.loads(line), tid, floor, now, buckets, anonymous_project is not None)
            except (KeyError, ValueError, TypeError, OverflowError, OSError, AttributeError):
                state["gap"] = True
        used = offset - state.get("offset", len(first))
        stream.seek(max(0, offset - 256))
        state.update(offset=offset, tail=hashlib.sha256(stream.read(min(offset, 256))).hexdigest(),
                     rows=[[*key, values] for key, values in buckets.items()])
        return state, used, offset < ident[2]


def accounts(gate, owner, scope):
    aliases = names(gate, owner)
    labels = {}
    for i, account in enumerate(list_accounts(gate, owner, scope), 1):
        name = aliases.get(account.tag, f"Conta {i}")
        while name in labels.values() or name in ("Todas as contas", UNKNOWN):
            name += f" · {i}"
        labels[account.tag] = name
    return labels


def anonymous_stats(gate, owner, scope, project, enabled=None):
    """Consentimento por projeto vinculado ao pareamento local."""
    with record(gate, owner, scope, "anonymous:" + project, time.time()) as state:
        if enabled is not None:
            state["enabled"] = enabled is True
        active = state.get("enabled") is True
    if enabled is False:
        with record(gate, owner, scope, "stats-full:" + project, time.time()) as cache:
            cache.pop("files", None)
            cache["revision"] = cache.get("revision", 0) + 1
    return active


def collect(service, owner, scope, home=None, now=None, budget=256 * 1024**2):
    now = int(now or time.time())
    floor = now - WINDOW
    home = home or Path.home() / ".codex"
    gate = service.gate
    project = project_key(service.project)
    include = anonymous_stats(gate, owner, scope, project)
    key = ("stats-full:" if include else "stats:") + project
    roster = list_accounts(gate, owner, scope)
    allowed = {a.tag for a in roster if a.number or project in a.projects}
    labels = accounts(gate, owner, scope)
    turns, history, goals, resets = {}, {}, {}, {}
    for tag in labels:
        with record(gate, owner, scope, tag, now) as state:
            resets[tag] = state.get("resets", [])
            history[tag] = state.get("history", [])
            goals[tag] = state.get("goals", [])
            if tag in allowed:
                turns.update(dict.fromkeys(state.get("turns", {}), tag))
    with record(gate, owner, scope, key, now) as state:
        old = state.get("files", {})
        rev = state.get("revision", 0)
    if include and not old:
        with record(gate, owner, scope, "stats:" + project, now) as base:
            old = base.get("files", {})
    partial = False
    files, rows, prompts = {}, [], {}
    try:
        threads = indexed(home, service.project, floor)
    except (sqlite3.Error, OSError, DesktopError):
        threads = []
        partial = True
    creators = {}
    hidden = anonymous_count = 0
    for tid, name, user, account, path, created in threads:
        if user and account and (user, account) not in creators:
            creators[user, account] = gate.desktop_accounts(owner, json.dumps([user, account]))[1]
        anonymous = creators.get((user, account)) not in allowed
        if anonymous and not include:
            hidden += 1
            continue
        token = digest(("anonymous/" if anonymous else "") + tid)
        try:
            data, used, more = scan(home, tid, path, old.get(token, {}), max(created, floor), now, max(0, budget),
                                    service.project if anonymous else None)
            budget -= used
            files[token] = data
            partial |= more or bool(data.get("gap"))
        except (ValueError, TypeError, AttributeError, OSError, DesktopError, RuntimeError):
            partial = True
            continue
        if anonymous:
            anonymous_count += 1
            for hour, _, model, effort, values in data["rows"]:
                rows.append((datetime.fromtimestamp(hour), None, None, model, effort, *values))
            continue
        try:
            title = " ".join(check_visible(name or "").split())
        except DesktopError:
            title = ""
        if not title or "@" in title or "://" in title or re.search(r"\S{32,}", title):
            title = "Chat"
        title = "".join(c for c in title if c.isprintable())[:40] + " · " + token[:5]
        for hour, turn, model, effort, values in data["rows"]:
            rows.append((datetime.fromtimestamp(hour), turns.get(turn), title, model, effort, *values))
            if turn:
                item = prompts.setdefault(turn, [datetime.fromtimestamp(hour), turns.get(turn), title, model, effort, 0])
                item[0] = max(item[0], datetime.fromtimestamp(hour))
                item[5] += values[0]
                if item[3:5] != [model, effort]:
                    item[3:5] = ["Misto", "—"]
    if include != anonymous_stats(gate, owner, scope, project):
        raise DesktopError("A cobertura mudou. Atualize o gráfico.")
    if threads or not partial:
        with record(gate, owner, scope, key, now) as state:
            if rev == state.get("revision", 0) and files != old:
                state.update(files=files, revision=rev + 1)
    if (roster != list_accounts(gate, owner, scope) or project_key(service.project) != project
            or include != anonymous_stats(gate, owner, scope, project)):
        raise DesktopError("As permissões mudaram. Atualize o gráfico.")
    verify_scope(gate, owner, scope)
    return dict(now=datetime.fromtimestamp(now), rows=rows, history=history, goals=goals, resets=resets, labels=labels,
                partial=partial, hidden=hidden, anonymous=anonymous_count, prompts=list(prompts.values()))


async def maintain(service):
    """Indexar aos poucos enquanto o bot está livre. Não iniciar consultas nem turnos."""
    from core.usage_profiles import scope_for
    await asyncio.sleep(60)
    while True:
        try:
            owner = service.gate.paired_user_id()
            if owner and service.project and not getattr(service, "running", None):
                scope = scope_for(service.gate, owner)
                await asyncio.to_thread(collect, service, owner, scope, budget=64 * 1024**2)
        except Exception as exc:
            logging.getLogger(__name__).warning("Histórico parcial (%s)", type(exc).__name__)
        await asyncio.sleep(900)
