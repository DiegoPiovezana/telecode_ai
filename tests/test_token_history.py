"""Histórico incremental, filtros e publicação exclusivamente com dados sintéticos."""
import json
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_desktop_menu as menu
from core.consumption import estimate, measured_rate, record
from core.telegram_settings import set_copy
from core.token_history import collect, note_turn, WINDOW, digest
from core.usage_charts import render, weeks, MODES
from core.usage_profiles import catalog_path


class History(unittest.IsolatedAsyncioTestCase):
    channel = menu.TelegramMenu.channel
    prepare = menu.TelegramMenu.prepare
    command = menu.TelegramMenu.command
    click = menu.TelegramMenu.click
    keys = staticmethod(menu.TelegramMenu.keys)

    async def asyncSetUp(self):
        await menu.TelegramMenu.asyncSetUp(self)
        self.tid = str(uuid4())
        self.now = int(time.time())
        self.home = self.root / "home"
        self.file = self.home / "sessions/2026/12/10" / ("rollout-demo-" + self.tid + ".jsonl")
        self.file.parent.mkdir(parents=True)
        self.add("session_meta", id=self.tid)
        self.add("turn_context", turn_id="one", effort="low", model="model-A")
        self.count(100, 100)
        self.count(100, 100)
        self.add("turn_context", turn_id="two", effort="high", model="model-B")
        self.count(400, 300)
        db = sqlite3.connect(self.home / "state_5.sqlite")
        with db:
            db.execute("""CREATE TABLE threads(id,name,creator_user_id,creator_account_id,rollout_path,created_at,
                        updated_at,cwd,source,model_provider,archived,attached_thread_parent_id,agent_role)""")
            db.execute("CREATE TABLE thread_spawn_edges(child_thread_id)")
            db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (self.tid, "Chat sintético", "usr", "B", str(self.file), self.now-60,
                        self.now, str(self.root), "vscode", "openai", 0, None, None))
        db.close()

    def add(self, kind, **fields):
        with self.file.open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(timestamp=datetime.fromtimestamp(self.now-1).isoformat(),
                                    type=kind, payload=fields)) + "\n")

    def count(self, total, last):
        self.add("event_msg", type="token_count", info=dict(total_token_usage=dict(total_tokens=total),
                                                           last_token_usage=dict(total_tokens=last)))

    def read(self, **kw):
        return collect(self.service, 42, self.scope, self.home, self.now, **kw)

    async def test_incremental_and_attribution(self):
        data = self.read()
        self.assertFalse(data["partial"])
        self.assertEqual(sorted(p[5] for p in data["prompts"]), [100,300])
        self.assertEqual([(r[1],r[3],r[4],r[5]) for r in data["rows"]],
                         [(None, "model-A", "low", 100), (None, "model-B", "high", 300)])
        note_turn(self.gate, 42, self.service.route, self.tid, "two")
        await self.service.permission(42, self.service.routes(42)[0], True)
        note_turn(self.gate, 42, self.service.routes(42)[0], self.tid, "one")
        self.count(480, 80)
        self.count(40, 40)
        for _ in range(2):
            rows = self.read()["rows"]
            self.assertEqual([r[5] for r in rows], [100, 420])
            self.assertEqual([r[1] for r in rows], [r.tag for r in self.accounts])
        blob = catalog_path(self.scope).with_suffix(".pace.sqlite").read_bytes()
        for secret in ("Chat sintético", self.tid, self.a.email, str(self.root)):
            self.assertNotIn(secret.encode(), blob)

    async def test_resume_partial_and_scope(self):
        self.assertTrue(self.read(budget=1)["partial"])
        self.assertEqual(sum(r[5] for r in self.read()["rows"]), 400)
        await self.service.permission(42, self.service.routes(42)[1], False)
        self.assertFalse(self.read()["rows"])

    async def test_anonymous_consent_and_scope(self):
        from core.token_history import anonymous_stats, project_key
        args = self.gate, 42, self.scope, project_key(self.service.project)
        with sqlite3.connect(self.home / "state_5.sqlite") as db:
            db.execute("UPDATE threads SET creator_user_id=NULL")
        db.close()
        self.assertEqual(self.read()["hidden"], 1)
        anonymous_stats(*args, True)
        self.assertFalse(self.read()["rows"])
        source = self.file.read_text(encoding="utf8").splitlines()
        meta = json.loads(source[0])
        meta["payload"]["cwd"] = str(self.service.project)
        source[0] = json.dumps(meta)
        self.file.write_text("\n".join(source)+"\n", encoding="utf8")
        for _ in range(2):
            data = self.read()
            self.assertEqual(sum(r[5] for r in data["rows"]), 400)
            self.assertTrue(all(r[1:3] == (None, None) for r in data["rows"]))
            self.assertEqual(data["anonymous"], 1)
        self.assertEqual(render(data, 4), render(dict(data, rows=[]), 4))
        anonymous_stats(*args, False)
        self.assertFalse(self.read()["rows"])

    async def test_secondary_uuid_in_indexed_filename(self):
        from core.token_history import scan
        renamed = self.file.with_name(self.file.stem + "_" + str(uuid4()) + ".jsonl")
        self.file.rename(renamed)
        def read(path):
            return scan(self.home, self.tid, str(path), {}, 0, self.now, 1024**2)[0]
        self.assertEqual(len(read(renamed)["rows"]), 2)
        with self.assertRaises(ValueError):
            read(renamed.with_name(self.file.stem + "_invalid.jsonl"))
        renamed.write_text(renamed.read_text().replace(self.tid, str(uuid4())))
        with self.assertRaises(ValueError):
            read(renamed)

    async def test_coverage_buttons(self):
        with patch("bot.usage_charts.report", return_value=b"png"):
            first = self.keys(await self.command("/consumo"))
            confirm = self.keys(await self.click(first["Cobertura · Só autorizadas"]))
            await self.click(confirm["Incluir totais anônimos"])
            page = self.keys(await self.command("/consumo"))
            self.assertIn("Cobertura · Inclui anônimas", page)
            self.b.start_turn.assert_not_called()

    async def test_no_untrusted_session(self):
        self.file.write_text(self.file.read_text().replace(self.tid, str(uuid4())))
        self.assertTrue(self.read()["partial"])
        self.assertFalse(self.read()["rows"])

    async def test_graphs_and_week_boundary(self):
        data = self.read()
        for mode in range(len(MODES)):
            self.assertTrue(render(data, mode).startswith(b"\x89PNG"))
        now = datetime(2026,12,14,12)
        rows = [(now-timedelta(days=days), None, "", "", "", n,0,0,0,0)
                for days, n in ((0,50),(1,10),(7,80),(8,900))]
        previous, current = weeks(rows, now)
        self.assertEqual(previous, [80,0,0,0,0,0,10])
        self.assertEqual(current, [50,0,0,0,0,0,0])
        self.assertNotEqual(render(data, 1, "unknown"), render(data, 1, self.accounts[1].tag))

    async def test_telegram_protection(self):
        with patch("bot.usage_charts.report", return_value=b"png") as generate:
            menu1 = await self.command("/consumo")
            self.assertTrue(self.bot.send_photo.await_args.kwargs["protect_content"])
            await self.click(self.keys(menu1)["📥 Exportar PNG"])
            self.bot.send_document.assert_not_called()
            set_copy(self.gate,42,self.scope,True)
            menu2 = await self.command("/consumo")
            await self.click(self.keys(menu2)["📥 Exportar PNG"])
            self.bot.send_document.assert_awaited_once()
            self.assertEqual(self.bot.send_document.await_args.kwargs["chat_id"],42)
            self.assertEqual(generate.call_count,3)
            await self.click(self.keys(await self.command("/consumo"))["Metas"])
            self.assertEqual(generate.call_args.args[-3:], (10, "all", 14))
            self.b.start_turn.assert_not_called()

    def test_retention(self):
        args = (self.gate,42,self.scope,self.accounts[0].tag)
        with record(*args, self.now) as state:
            state.update(history=[[self.now,80,self.now+10,40]], goals=[[self.now,self.now,self.now+10]], turns={digest("one"):self.now})
        with record(*args, self.now+WINDOW+1) as state:
            self.assertEqual(state["history"],[])
            self.assertEqual(state["goals"],[])
            self.assertEqual(state["turns"],{})

    def test_weighting_and_renewal(self):
        samples = [[i*3600, 100-i, 604800, 80] for i in range(25)]
        samples.extend([[i*3600, 100-(i-25)*3, 1209600, 80] for i in range(25,50)])
        self.assertAlmostEqual(measured_rate(samples, 49*3600), 100*0.75/1.75)
        state = {"history":samples}
        hours, observed = estimate(state,28,1209600,49*3600)
        self.assertTrue(observed)
        self.assertLess(hours,48)
