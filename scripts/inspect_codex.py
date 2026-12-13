import os, json, sqlite3, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import Config

codex_dir = str(Config.CODEX_HOME)
print('Ambiente Codex do bot:', codex_dir)
print('Pasta de sessões existe:', os.path.exists(os.path.join(codex_dir, 'sessions')))
if os.path.exists(os.path.join(codex_dir, 'sessions')):
    print('Total de sessões:', len(os.listdir(os.path.join(codex_dir, 'sessions'))))

idx_file = os.path.join(codex_dir, 'session_index.jsonl')
if os.path.exists(idx_file):
    with open(idx_file, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]
        print('Registros no índice de sessões:', len(lines))
        if lines:
            print('Campos do último registro:', list(json.loads(lines[-1]).keys()))
            last = json.loads(lines[-1])
            print('ID do último registro:', last.get('id'), 'cwd:', last.get('cwd'), 'modelo:', last.get('model'))

db_path = os.path.join(codex_dir, 'thread_history_1.sqlite')
if os.path.exists(db_path):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
    print('Tabelas SQLite:', [r[0] for r in cur.fetchall()])
