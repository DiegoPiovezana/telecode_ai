"""Prazos locais e amostras semanais autenticadas. Sem conteúdo, login ou e-mail."""
from contextlib import closing, contextmanager
from datetime import datetime
import hmac
import json
import logging
import re
import sqlite3
import time

from core.desktop_rpc import DesktopError
from core.limit_display import WEEKLY_USE_HOURS, availability, codex_bucket, _window

FORMAT = "%d/%m/%Y %H:%M"
INVALID = "Prazo inválido. Use DD/MM/AAAA HH:MM no horário do PC ou de 1 a 167 horas de antecipação."


def parse(mode, value, now):
    value = value.strip()
    if mode == "off":
        return None
    if mode == "lead" and re.fullmatch(r"[0-9]{1,3}", value) and 0 < int(value) < 168:
        return [mode, int(value)]
    if mode == "fixed":
        try:
            moment = datetime.strptime(value, FORMAT)
            stamp = int(moment.timestamp())
            if stamp > now and datetime.fromtimestamp(stamp) == moment:
                return [mode, stamp]
        except (ValueError, OSError, OverflowError):
            pass
    raise DesktopError(INVALID)


def describe(plan):
    if not plan:
        return "Renovação semanal"
    if plan[0] == "lead":
        return f"{plan[1]}h antes de cada renovação"
    return datetime.fromtimestamp(plan[1]).strftime(FORMAT)


@contextmanager
def record(gate, owner, scope, tag, now, root=None):
    from core.usage_profiles import catalog_path, verify_scope
    verify_scope(gate, owner, scope)
    path = catalog_path(scope, root).with_suffix(".pace.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
        raise DesktopError("Pasta de previsões indisponível.")

    def proof(payload):
        return gate.usage_catalog_proof(owner, "pace:v1:" + scope, [tag, payload])

    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS pace(tag TEXT PRIMARY KEY, payload TEXT, mac TEXT)")
        row = db.execute("SELECT payload, mac FROM pace WHERE tag=?", (tag,)).fetchone()
        if row and not hmac.compare_digest(row[1], proof(row[0])):
            raise DesktopError("A assinatura da previsão não confere.")
        state = json.loads(row[0]) if row else {}
        plan = state.get("plan")
        if plan and plan[0] == "fixed" and min(plan[1], state.get("end") or plan[1]) <= now:
            state.pop("plan")
        if state.get("end") and state["end"] <= now:
            for key in ("end", "points", "notified"):
                state.pop(key, None)
        yield state
        verify_scope(gate, owner, scope)
        payload = json.dumps(state, separators=(",", ":"), allow_nan=False)
        if not state:
            if row:
                db.execute("DELETE FROM pace WHERE tag=?", (tag,))
        elif not row or payload != row[0]:
            db.execute("INSERT OR REPLACE INTO pace VALUES (?,?,?)", (tag, payload, proof(payload)))


def current(gate, owner, scope, tag):
    with record(gate, owner, scope, tag, time.time()) as state:
        return state.get("plan")


def configure(gate, owner, scope, row, expected, mode, value):
    from core.usage_profiles import list_accounts
    now = time.time()
    plan = parse(mode, value, now)
    if row not in list_accounts(gate, owner, scope):
        raise DesktopError("A conta mudou. Abra o painel novamente.")
    with record(gate, owner, scope, row.tag, now) as state:
        if state.get("plan") != expected:
            raise DesktopError("O prazo mudou. Atualize o painel.")
        if plan:
            state["plan"] = plan
        else:
            state.pop("plan", None)
    return plan


def estimate(state, week, end, now):
    """Uma leitura por intervalo de 15 minutos. Ignorar aumentos e fronteiras de ciclo."""
    now = int(now)
    points = state.get("points", [])
    if points and now < points[-1][0]:
        return WEEKLY_USE_HOURS, False
    if state.get("end") and abs(end - state["end"]) > 300:
        points = []
        if (state.get("plan") or [None])[0] == "fixed":
            state.pop("plan")
    if points and week > points[-1][1]:
        points = []
    points = [p for p in points if now - p[0] <= 48 * 3600]
    if not points or now - points[-1][0] >= 900:
        points.append([now, week])
    state.update(points=points, end=end)
    hours = (now - points[0][0]) / 3600
    spent = points[0][1] - week
    drops = sum(a[1] > b[1] for a, b in zip(points, points[1:]))
    if hours >= 12 and len(points) >= 2 * hours and (spent < 5 or drops < 3):
        # Com pouco movimento, misturar seis horas no ritmo inicial para suavizar a previsão.
        return min(168, max(5, (hours + 6) * 100 / (spent + 600 / WEEKLY_USE_HOURS))), True
    if hours < 6 or drops < 3 or spent < 5:
        return WEEKLY_USE_HOURS, False
    return min(168, max(5, hours * 100 / spent)), True


def effective_target(plan, end):
    if not plan:
        return end
    return min(end, plan[1]) if plan[0] == "fixed" else end - plan[1] * 3600


def observed(gate, owner, scope, tag, data, now, *, root=None):
    bucket = codex_bucket(data)
    for key in ("primary", "secondary"):
        item = bucket.get(key)
        if isinstance(item, dict) and type(item.get("windowDurationMins")) is int and item["windowDurationMins"] == 10080:
            week, end = _window(item, now)
            if week is not None and end and end > now:
                try:
                    with record(gate, owner, scope, tag, now, root) as state:
                        hours, measured = estimate(state, week, end, now)
                        target = effective_target(state.get("plan"), end)
                        return availability(data, now, target=target, hours_full=hours, measured=measured)
                except (sqlite3.Error, OSError, ValueError, TypeError, DesktopError):
                    from core.usage_profiles import verify_scope
                    verify_scope(gate, owner, scope)
                    logging.getLogger(__name__).warning("Previsão local indisponível. Usando renovação real.")
    return availability(data, now)


def risk_notice(gate, owner, scope, tag, status, *, sent=False):
    """Evita avisos repetidos, inclusive após reiniciar a bandeja."""
    now = time.time()
    if not status or not status.risk or not status.target:
        return False
    with record(gate, owner, scope, tag, now) as state:
        end = state.get("end")
        if not end or end <= now:
            return False
        plan = state.get("plan")
        target = effective_target(plan, end)
        if target != status.target or abs(state.get("notified", 0) - target) < 60:
            return False
        if sent:
            state["notified"] = target
        return True
