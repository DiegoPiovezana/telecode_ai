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
                     "Modelo " + "ABC"[j], ("high","medium","low")[j], n, n-400, n//2, 400, 100))
    for j, tag in enumerate(history):
        history[tag].append([date.timestamp(), (90-i*(10+j))%101, date.timestamp()+600+(6-i%7)*86400, (72-i*19)%101])
for mode in range(len(MODES)):
    target = Path(sys.argv[1]) / f"chart-{mode}.png"
    target.write_bytes(render(dict(rows=rows, partial=False, now=now, history=history,
                                   labels={"a":"Trabalho", "b":"Casa"}), mode))
