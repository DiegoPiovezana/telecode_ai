import os, json, sqlite3

codex_dir = os.path.expanduser('~/.codex')
print('sessions exists:', os.path.exists(os.path.join(codex_dir, 'sessions')))
if os.path.exists(os.path.join(codex_dir, 'sessions')):
    print('sessions count:', len(os.listdir(os.path.join(codex_dir, 'sessions'))))

idx_file = os.path.join(codex_dir, 'session_index.jsonl')
if os.path.exists(idx_file):
    with open(idx_file, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]
        print('session_index lines count:', len(lines))
        if lines:
            print('sample session_index keys:', list(json.loads(lines[-1]).keys()))
            last = json.loads(lines[-1])
            print('sample id:', last.get('id'), 'cwd:', last.get('cwd'), 'model:', last.get('model'))

db_path = os.path.join(codex_dir, 'thread_history_1.sqlite')
if os.path.exists(db_path):
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
    print('sqlite tables:', [r[0] for r in cur.fetchall()])
