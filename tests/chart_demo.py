"""Dados fictícios para as capturas do build WPF com o Python empacotado."""
from datetime import datetime, timedelta
from pathlib import Path
import sys

from core.usage_charts import MODES, render

now = datetime(2026, 12, 10, 22, 15)
rows = []
history = {"a": [], "b": []}
for i in range(14):
    date = now - timedelta(days=13-i)
    for j in range(3):
        stamp = date - timedelta(hours=(i*3+j*4) % 16)
        n = (1+(i+j*5)**2 % 17)*3112*(3-j)
        rows.append((stamp, ("a","b",None)[j], ("Relatório semanal", "Painel de contas", "Revisão")[j],
                     "Modelo " + "ABC"[j], ("high","medium","low")[j], n, n-400, n//2, 400, 100,
                     ("confirmed", "estimated", "unknown")[j]))
    for j, tag in enumerate(history):
        history[tag].append([date.timestamp(), (90-i*(10+j))%101, date.timestamp()+600+(6-i%7)*86400, (72-i*19)%101])
resets = {"a": [dict(at=(now-timedelta(days=i, hours=9)).timestamp(), kinds=[kind],
                     before=before, after=after)
                for i, kind, before, after in (
                    (1, "short", [0,50,0], [100,50,0]),
                    (4, "bank", [20,10,1], [100,100,0]),
                    (6, "added", [80,65,0], [80,65,1]),
                    (11, "weekly", [10,5,0], [10,100,0]),
                    (25, "expired", [30,50,1], [30,50,0]),
                    (50, "early", [30,20,0], [80,100,0]))]}
for mode in range(len(MODES)):
    goals = {}
    if mode == 10:
        for tag in history:
            history[tag] = []
            goals[tag] = []
            for i in range(14):
                t = (now - timedelta(days=13-i, hours=5)).timestamp()
                end = t + 86400
                history[tag].extend([[t, 60, end, 90], [t+18000, 55-i, end, 20]])
                goals[tag].append([t, t, end])
    if mode == 13:
        history = {"a": []}
        for i in range(14):
            t = (now-timedelta(days=13-i, hours=9)).timestamp()
            weekly = (30, 15, 100, 85, 70, 56, 43, 34, 20, 100, 85, 62, 50, 36)[i]
            history["a"].append([t, weekly, t+86400, [90, 70, 30, 65, 80, 15, 65, 80, 55, 100, 70, 45, 100, 80][i]])
    target = Path(sys.argv[1]) / f"chart-{mode}.png"
    prompts = [[r[0], r[1], r[2], r[3], r[4], r[5], r[10]] for r in rows]
    target.write_bytes(render(dict(rows=rows, prompts=prompts, partial=False, resets=resets, now=now, history=history, goals=goals,
                                   labels={"a":"Trabalho", "b":"Casa"}), mode))
