"""Disponibilidade, renovação e prioridade sem dados de identificação da conta."""

import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime


def codex_bucket(data):
    buckets = data.get("rateLimitsByLimitId")
    snapshot = buckets.get("codex") if isinstance(buckets, dict) else None
    if snapshot is None and not buckets:
        snapshot = data.get("rateLimits")
    if not isinstance(snapshot, dict) or snapshot.get("limitId") not in (None, "codex"):
        return {}
    return snapshot


MISSING = "indisponível"


def renewal(timestamp, now):
    if type(timestamp) is not int or not 0 < timestamp < 253402300800:
        return MISSING
    if timestamp <= now:
        return "aguardando atualização"
    minutes = math.ceil((timestamp - now) / 60)
    days, remaining = divmod(minutes, 1440)
    hours, minutes = divmod(remaining, 60)
    parts = [f"{amount}{unit}" for amount, unit in ((days, "d"), (hours, "h"), (minutes, "min")) if amount]
    try:
        local = datetime.fromtimestamp(timestamp).strftime("%d/%m %H:%M")
    except (OSError, OverflowError, ValueError):
        return MISSING
    return f"em {' '.join(parts)} ({local})"


WEEKLY_USE_HOURS = 48


def _window(item, now):
    used = item.get("usedPercent")
    reset = item.get("resetsAt")
    if type(reset) is not int or not 0 < reset < 253402300800:
        reset = None
    if (type(used) not in (int, float) or not 0 <= used < math.inf
            or (reset is not None and reset <= now)):
        return None, reset
    return max(0, 100 - used), reset


def _bar(value):
    filled = 0 if value == 0 else 10 if value == 100 else min(9, max(1, round(value / 10)))
    return "▰" * filled + "▱" * (10 - filled)


def _when(reset, now):
    value = renewal(reset, now)
    return "renova " + value if value.startswith("em ") else "renovação " + value


@dataclass(frozen=True)
class Availability:
    text: str
    priority: tuple
    compact: str
    remaining: tuple


def availability(data, now):
    bucket = codex_bucket(data)
    windows = {}
    for key in ("primary", "secondary"):
        item = bucket.get(key)
        if isinstance(item, dict) and type(item.get("windowDurationMins")) is int:
            windows[item["windowDurationMins"]] = _window(item, now)
    short, soon = windows.get(300, (None, None))
    week, end = windows.get(10080, (None, None))
    credits = data.get("rateLimitResetCredits")
    count = credits.get("availableCount") if isinstance(credits, dict) else None
    if type(count) is not int or count < 0:
        count = None
    items = credits.get("credits") if count else None
    expiries = sorted(x["expiresAt"] for x in items if isinstance(x, dict)
                      and x.get("status") == "available" and type(x.get("expiresAt")) is int
                      and now < x["expiresAt"] < 253402300800) if isinstance(items, list) else []
    credit = f"Resets bancados · {count if count is not None else MISSING}"
    if count and expiries:
        credit += " · " + ("primeiro " if count > 1 else "") + "expira " + renewal(expiries[0], now)
    elif count:
        credit += " · validade indisponível"

    if week == 0:
        lines = ["🔴 Limite semanal esgotado · " + _when(end, now)]
        key = (1, end or math.inf)
    elif short == 0 and week is not None:
        lines = ["🟠 Limite 5h esgotado · " + _when(soon, now)]
        key = (1, soon or math.inf)
    else:
        if short is None or week is None:
            lines = ["⚪ Disponibilidade não confirmada"]
            key = (2,)
        else:
            lines = ["🟢 Disponível"]
            # Antecipar saldos em risco de vencer. Um reset próximo conta
            # como até uma janela extra, com peso decrescente até 48 horas.
            hours = (end - now) / 3600 if end else math.inf
            bonus = max(0, WEEKLY_USE_HOURS - (expiries[0] - now) / 3600) if expiries else 0
            margin = hours - WEEKLY_USE_HOURS * week / 100 - bonus
            key = (0, margin, -short, -week)
        for name, value, reset in (("5h", short, soon), ("Semanal", week, end)):
            if value is None:
                lines.append(name + " · " + ("aguardando atualização" if reset and reset <= now else MISSING))
                continue
            line = f"{name} · {value:g}% disponível".replace(".", ",")
            if name == "5h" or (reset and reset - now <= WEEKLY_USE_HOURS * 3600):
                line += " · " + _when(reset, now)
            lines.extend([line, _bar(value)])
    summary = [line.split(" (")[0] for line in lines if not line.startswith(("▰", "▱"))]
    if count:
        summary.append(credit.split(" (")[0])
    return Availability("\n".join(lines + [credit]), key, "\n".join(summary), (short, week))


def format_limits(data, now):
    return availability(data, now).text


def order_key(name, status, priority):
    label = "".join(c for c in unicodedata.normalize("NFD", name.casefold()) if not unicodedata.combining(c))
    label = re.sub(r"\d+", lambda m: m[0].zfill(20), label)
    return ((status.priority if status else (2,)) if priority else (), label)
