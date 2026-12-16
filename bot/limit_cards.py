"""Detalhes de cota no Telegram. Só usa os dados da consulta já realizada."""
import time
from datetime import datetime

from core.limit_display import Availability, _bar, renewal
from core.usage_goals import fmt


def _time(stamp, now, dates):
    value = renewal(stamp, now)
    return value if dates else value.split(" (")[0]


def _pace(goal, now, dates):
    if goal.rate is None:
        return ["🎯 Sem tempo útil até o prazo", f"Sobra prevista · {fmt(goal.left)} pp"]
    lines = ["🎯 Meta de consumo semanal"]
    if goal.start > now:
        lines.append("A partir da renovação de 5h")
    lines.append(f"Meta · {fmt(goal.rate)} pp/h · {fmt(goal.rate*24)} pp/dia")
    if goal.actual:
        speed, hours = goal.actual
        gap = speed - goal.rate
        lines.append(f"Real · {fmt(speed)} pp/h · {fmt(speed*24)} pp/dia")
        lines.append("Ritmo dentro da meta" if abs(gap) < .005 else
                     f"{'↗' if gap > 0 else '↘'} {fmt(abs(gap))} pp/h {'acima' if gap > 0 else 'abaixo'} da meta")
        lines.append(f"Amostra · {fmt(hours)}h nas últimas 24h")
    else:
        lines.append("Real · aguardando 2h de leituras")
    lines += ["", "🗓 Metas acumuladas"]
    for first, second in ((1, 5), (24, 48)):
        lines.append("    ".join(f"{h}h · {fmt(goal.amount(now+h*3600))} pp" for h in (first, second)))
    lines += ["", "📈 Previsão semanal", f"Sobra no prazo · {fmt(goal.left)} pp"]
    if not goal.left and goal.forecast > 0:
        end = goal.start + goal.balance * 3600 / goal.forecast
        lines.append(f"Saldo zera em ≈ {fmt((end-now)/3600)}h")
        if dates:
            lines.append(datetime.fromtimestamp(end).strftime("Estimativa · %d/%m às %H:%M"))
    return lines


def limit_card(status, now=None, *, dates=True):
    if not isinstance(status, Availability):
        return status.text if dates else status.relative
    now = time.time() if now is None else now
    short, week = status.remaining[:2]
    state = ("🔴 Limite semanal esgotado" if week == 0 else
             "🟠 Limite 5h esgotado" if short == 0 else
             "⚪ Disponibilidade não confirmada" if None in (short, week) else "🟢 Disponível")
    lines = [state]
    windows = [("⏳ 5h", short, status.resets[0]), ("📆 Semanal", week, status.resets[1])]
    if week == 0:
        windows.reverse()
    for index, (name, value, reset) in enumerate(windows):
        label = "indisponível" if value is None else f"{value:g}% disponível".replace(".", ",")
        if index or value != 0:
            lines += ["", f"{name} · {label}"]
            if value is not None:
                lines.append(_bar(value))
        when = _time(reset, now, dates)
        lines.append(("Renova " if when.startswith("em ") else "Renovação · ") + when)
    credits = status.credits
    lines += ["", f"🎟 Resets bancados · {credits if credits is not None else 'indisponível'}"]
    if credits:
        what = "Primeiro expira " if credits > 1 else "Expira "
        lines.append(what + _time(status.expiry, now, dates) if status.expiry and status.expiry > now else "Validade indisponível")
    if status.target and status.resets[1] and status.target < status.resets[1]:
        due = "Termina " + _time(status.target, now, dates) if status.target > now else "Vencido neste ciclo"
        lines += ["", "🎯 Prazo de consumo", due]
    if status.goal:
        lines += ["", *_pace(status.goal, now, dates)]
    if status.target and week:
        source = "observado" if status.measured else "inicial"
        lines.append(f"Ritmo {source} · {fmt(status.hours_full)}h para 100%")
    if status.risk:
        lines += ["", status.risk]
    return "\n".join(lines)
