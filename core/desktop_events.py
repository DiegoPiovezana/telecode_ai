"""Leitura incremental de sinais do Desktop em conversas previamente autorizadas."""

import json
import os
import re
from datetime import datetime
from pathlib import Path

from core.conversation_release import _file_id
from core.desktop_rpc import DesktopError, canonical_id

MAX_LINE = 4 * 1024 * 1024
TOOLS = {"request_user_input", "request_user_input_async", "send_message_to_user_async"}
LIMITS = {"usage_limit_exceeded": "usage", "usageLimitExceeded": "usage",
          "context_window_exceeded": "context", "contextWindowExceeded": "context"}


def classify(record, turn, since):
    try:
        if datetime.fromisoformat(record["timestamp"]).timestamp() < since:
            return None
        body = record["payload"]
        if not isinstance(body, dict) or body.get("turn_id", turn) != turn:
            return None
        kind = body.get("type")
        if record["type"] == "response_item" and kind in ("function_call", "custom_tool_call"):
            name = str(body.get("name", "")).split("__")[-1].split(".")[-1]
            if name in TOOLS:
                return "attention" if name == "send_message_to_user_async" else "question"
        if record["type"] == "event_msg" and kind in ("task_complete", "turn_complete", "turn_aborted", "error"):
            error = body.get("error")
            if not isinstance(error, dict):
                error = body
            for code in (error.get("codex_error_info"), error.get("codexErrorInfo"), body.get("reason")):
                if isinstance(code, str) and code in LIMITS:
                    return LIMITS[code]
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


class EventTail:
    def __init__(self, since, home=None):
        self.since = since
        self.root = (home or Path.home() / ".codex") / "sessions"
        self.positions = {}

    def poll(self, rows, allowed):
        result = {}
        self.positions = {k: v for k, v in self.positions.items() if k in rows and rows[k].tag in allowed}
        for tid, item in rows.items():
            if item.tag not in allowed or not item.path or not canonical_id(tid):
                continue
            try:
                event = self.read(item)
                if event:
                    result[tid] = event
            except (OSError, DesktopError, ValueError, TypeError, RuntimeError):
                continue
        return result

    def read(self, item):
        path = Path(item.path)
        if (not path.is_absolute() or len(path.parts) < 5 or not path.name.startswith("rollout-")
                or not path.name.endswith("-" + item.tid + ".jsonl")
                or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(path.parent.parts[-3:]))):
            return None
        target = self.root.joinpath(*path.parts[-4:])
        info = target.lstat()
        if info.st_mtime < self.since:
            return None
        identity = _file_id(info)[:2]
        prior, offset, discarding = self.positions.get(item.tid, (None, 0, False))
        if prior == identity and offset == info.st_size:
            return None
        if target.resolve(strict=True) != target or not target.samefile(path):
            return None
        signal = None
        with target.open("rb") as stream:
            if _file_id(os.fstat(stream.fileno()))[:2] != identity:
                return None
            if prior != identity or info.st_size < offset:
                first = stream.readline(MAX_LINE + 1)
                if not first.endswith(b"\n"):
                    return None
                meta = json.loads(first)
                if not isinstance(meta, dict) or meta.get("type") != "session_meta":
                    return None
                details = meta.get("payload")
                if (not isinstance(details, dict) or details.get("id") != item.tid
                        or details.get("originator") != "Codex Desktop" or details.get("agent_role")
                        or details.get("thread_source") not in (None, "user")):
                    return None
                offset = max(stream.tell(), info.st_size - MAX_LINE)
                discarding = offset > stream.tell()
            stream.seek(offset)
            end = min(info.st_size, offset + 2 * MAX_LINE)
            while stream.tell() < end:
                line = stream.readline(min(MAX_LINE + 1, end - stream.tell()))
                if not line.endswith(b"\n"):
                    if discarding or len(line) > MAX_LINE:
                        discarding = True
                        offset = stream.tell()
                    break
                offset = stream.tell()
                if discarding or len(line) > MAX_LINE:
                    discarding = False
                    continue
                if not any(word in line for word in (b"request_user_input", b"send_message_to_user_async",
                                                      b"usage_limit_exceeded", b"usageLimitExceeded",
                                                      b"context_window_exceeded", b"contextWindowExceeded")):
                    continue
                try:
                    event = classify(json.loads(line), item.turn, self.since)
                except (ValueError, RecursionError):
                    continue
                if event and signal not in ("context", "usage"):
                    signal = event
        self.positions[item.tid] = identity, offset, discarding
        return signal
