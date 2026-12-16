import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from core.desktop_rpc import DesktopError
from core.history_sources import expose


@unittest.skipUnless(os.name == "nt", "Travas do Windows")
class Sources(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home, self.root, self.project = root / "worker", root / "desktop", root / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.folder = self.root / "sessions/2026/12/16"
        self.folder.mkdir(parents=True)
        self.tid, self.uid = str(uuid4()), str(uuid4())
        self.target = self.folder / f"rollout-2026-{self.tid}.jsonl"
        self.source = self.folder / f"rollout-2026-{self.uid}.jsonl"
        self.write(self.target, self.tid, self.project, dict(thread_id=self.uid, end_byte_offset=1))
        self.write(self.source, self.uid, self.project)
        self.busy = self.enterContext(patch("core.conversation_lock.writer_in_use", return_value=False))

    def write(self, path, tid, project, base=None):
        meta = dict(id=tid, cwd=str(project), history_base=base)
        path.write_text(json.dumps(dict(type="session_meta", payload=meta)) + "\n", encoding="utf8")

    def open(self, stack):
        return expose(stack, self.home, self.root, self.target, self.tid, self.project)

    def test_busy_and_other_project(self):
        self.busy.return_value = True
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.busy.return_value = False
        self.write(self.source, self.uid, self.home)
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.assertEqual(self.source.stat().st_nlink, 1)

    def test_duplicate_and_cycle_cleanup(self):
        other = self.folder / f"rollout-2025-{self.uid}.jsonl"
        self.write(other, self.uid, self.project)
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        other.unlink()
        self.write(self.source, self.uid, self.project, dict(thread_id=self.tid, end_byte_offset=1))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)
        self.assertEqual(self.source.stat().st_nlink, 1)
        self.assertFalse(list(self.home.rglob("*.jsonl")))

    def test_segmented_history_returns_to_first_file_under_same_lock(self):
        from compression import zstd
        latest, previous = str(uuid4()), str(uuid4())
        initial = self.target.with_suffix(".jsonl.zst")
        self.write(self.target, self.tid, self.project)
        initial.write_bytes(zstd.compress(self.target.read_bytes()))
        self.target.unlink()
        middle = self.folder / f"rollout-2026-{self.tid}_{previous}.jsonl"
        self.write(middle, self.tid, self.project, dict(thread_id=self.tid, end_byte_offset=1))
        middle.with_suffix(".jsonl.zst").write_bytes(zstd.compress(middle.read_bytes()))
        middle.unlink()
        self.target = self.folder / f"rollout-2026-{self.tid}_{latest}.jsonl"
        self.write(self.target, self.tid, self.project, dict(thread_id=previous, end_byte_offset=1))
        self.busy.return_value = True
        with ExitStack() as stack:
            links = self.open(stack)
            self.assertEqual(len(links), 2)
            for original, alias, _ in links:
                self.assertFalse(self.target.samefile(alias))
                with self.assertRaises(PermissionError), original.open("ab"):
                    pass
        self.assertTrue(all(not link.exists() for _, link, _ in links))
        self.write(self.target, self.tid, self.project, dict(thread_id=latest, end_byte_offset=1))
        with self.assertRaises(DesktopError), ExitStack() as stack:
            self.open(stack)

    def test_archived_compressed_read_only(self):
        from compression import zstd
        archived = self.root / "archived_sessions" / (self.source.name + ".zst")
        archived.parent.mkdir()
        archived.write_bytes(zstd.compress(self.source.read_bytes()))
        self.source.unlink()
        with ExitStack() as stack:
            original, alias, info = self.open(stack)[0]
            self.assertTrue(alias.samefile(archived))
            for path in (original, alias):
                with self.assertRaises(PermissionError):
                    with path.open("ab"):
                        pass
        self.assertFalse(alias.exists())
        self.assertEqual(archived.stat().st_nlink, 1)
