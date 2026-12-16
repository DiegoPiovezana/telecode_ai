"""Exercício local opcional. Dois App Servers, um modelo HTTP em loopback e um perfil temporário."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import asynccontextmanager
from uuid import uuid4
from unittest.mock import MagicMock

from core.desktop import Desktop
from core.desktop_outbox import Outbox

CLI = Path.home() / ".codex/packages/app-server-daemon/current/bin/codex.exe"


class OfflineApp:
    def __init__(self, proc):
        self.proc = proc
        self.serial = 0

    async def send(self, data):
        self.proc.stdin.write((json.dumps(data) + "\n").encode())
        await self.proc.stdin.drain()

    async def wait_for(self, **fields):
        async with asyncio.timeout(35):
            while line := await self.proc.stdout.readline():
                obj = json.loads(line)
                if all(obj.get(k) == v for k, v in fields.items()):
                    return obj
            raise RuntimeError("O processo de teste foi encerrado.")

    async def call(self, method, params):
        if method == "account/read":
            return {"account":{"type":"chatgpt","email":"a@example.test"},"userId":"local-test",
                    "workspaceRouting":{"chatgptAccountId":"w"}}
        if method == "accountSession/list":
            return {"activeSessionId":"s","sessions":[{"isActive":True,"sessionId":"s",
                    "userId":"local-test","selectedWorkspaceAccountId":"w"}]}
        self.serial += 1
        await self.send(dict(id=self.serial, method=method, params=params))
        response = await self.wait_for(id=self.serial)
        if "error" in response:
            raise RuntimeError(method, response["error"]["code"], response["error"]["message"][:220])
        return response["result"]


@asynccontextmanager
async def offline_app(home, *, executable=CLI):
    keys = {"PATH", "SYSTEMROOT", "TEMP", "TMP", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env.update(CODEX_HOME=str(home), CODEX_SQLITE_HOME=str(home))
    proc = await asyncio.create_subprocess_exec(
        str(executable), "app-server", "--stdio", env=env, cwd=home,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        limit=8*1024*1024)
    client = OfflineApp(proc)
    try:
        await client.call("initialize", {"clientInfo": {"name": "telecodeai_local_test", "version": "1.0"},
                                         "capabilities": {"experimentalApi": True}})
        await client.send({"method": "initialized"})
        yield client
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.communicate()


async def serve_model(calls, *, pause=None, reply=None, public_summary=None):
    async def model(reader, writer):
        try:
            header = (await reader.readuntil(b"\r\n\r\n")).decode().splitlines()
            headers = dict(line.lower().split(": ", 1) for line in header[1:] if ": " in line)
            body = await reader.readexactly(int(headers.get("content-length", 0)))
            if not header[0].startswith("POST "):
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            calls.append(body)
            if pause is not None:
                await pause(body)
            rid = "resp_" + uuid4().hex
            message = {"type":"message", "id":"msg_" + uuid4().hex, "role":"assistant",
                       "content":[{"type":"output_text", "text":"sintetico-" + str(len(calls))}]}
            if reply:
                message = reply(len(calls), message)
            extra = []
            if public_summary:
                reason = dict(type="reasoning", id="rs_local", summary=[])
                extra.append(dict(type="response.output_item.added", output_index=0, item=reason))
                part = dict(type="summary_text", text="")
                extra.append(dict(type="response.reasoning_summary_part.added", output_index=0,
                                  item_id="rs_local", summary_index=0, part=part))
                extra.append(dict(type="response.reasoning_summary_text.delta", output_index=0,
                                  item_id="rs_local", summary_index=0, delta=public_summary))
                done = dict(reason, summary=[dict(part, text=public_summary)])
                extra.append(dict(type="response.output_item.done", output_index=0, item=done))
            events = [
                {"type":"response.created","response":{"id":rid}},
                *extra,
                {"type":"response.output_item.done", "output_index":int(bool(extra)), "item":message},
                {"type":"response.completed","response":{"id":rid,"status":"completed","output":[message],
                    "usage":{"input_tokens":120,"output_tokens":10,"total_tokens":130,
                             "input_tokens_details":{"cached_tokens":80},"output_tokens_details":{"reasoning_tokens":2}}}}]
            data = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\nContent-Length: "
                         + str(len(data)).encode() + b"\r\n\r\n" + data)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    http = await asyncio.start_server(model, "127.0.0.1", 0)
    port = http.sockets[0].getsockname()[1]
    return http, port


@unittest.skipUnless(os.environ.get("TELECODEAI_CODEX_INTEGRATION") == "1", "requer Codex local e loopback")
class QueueIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_native_queue(self):
        calls = []
        http, port = await serve_model(calls)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "config.toml").write_text(
                'model = "gpt-5.4"\nmodel_provider = "localtest"\n'
                'approval_policy = "on-request"\nsandbox_mode = "read-only"\n'
                '[model_providers.localtest]\nname = "Test"\nwire_api = "responses"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\nrequest_max_retries=0\nstream_max_retries=0\n',
                encoding="utf-8")
            async with http, offline_app(home) as owner, offline_app(home) as bridge:
                thread = (await owner.call("thread/start", {"cwd":str(home)}))["thread"]
                tid = thread["id"]
                def text(value):
                    return [{"type":"text","text":value}]
                await owner.call("turn/start", {"threadId":tid, "input":text("pergunta-original")})
                turn = (await owner.wait_for(method="turn/completed"))["params"]["turn"]
                self.assertEqual(turn["status"],"completed")
                r = await bridge.call("thread/read", {"threadId":tid,"includeTurns":False})
                self.assertEqual(r["thread"]["status"]["type"],"notLoaded")
                @asynccontextmanager
                async def proxy(*, allow_input):
                    yield bridge

                gate = MagicMock()
                gate.paired_user_id.return_value = 42
                gate.desktop_accounts.return_value = (("tag",), "tag")
                box = Outbox(home / "test-receipts.sqlite")
                app = Desktop(home, True, gate=gate, connector=proxy, outbox=box)
                rev, _, visible, _ = await app.history(42, tid)
                self.assertIn("pergunta-original", visible)
                self.assertEqual(rev.method, "thread/queue/add")
                client_id = await app.send(42, rev, "pergunta-telegram")
                self.assertTrue(box.busy())
                done = (await owner.wait_for(method="turn/completed"))["params"]
                self.assertEqual(done["threadId"], tid)
                self.assertEqual(done["turn"]["status"],"completed")
                self.assertEqual(len(calls),2)
                self.assertIn(b"pergunta-original", calls[-1])
                self.assertIn(b"sintetico-1", calls[-1])
                self.assertIn(b"pergunta-telegram", calls[-1])
                page=await bridge.call("thread/turns/list", {"threadId":tid,"itemsView":"full","limit":2})
                self.assertEqual(len(page["data"]),2)
                self.assertTrue(any(item.get("clientId") == client_id for item in page["data"][0]["items"]))
                self.assertEqual(await app.status(42, tid, client_id), ("completed","sintetico-2"))
                self.assertFalse(box.busy())
                self.assertIn("sintetico-2", json.dumps(page))
                self.assertEqual((await bridge.call("thread/queue/list",{"threadId":tid}))["data"],[])

if __name__ == "__main__":
    unittest.main()
