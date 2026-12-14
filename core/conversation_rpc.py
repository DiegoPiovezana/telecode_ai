"""Sessão de conversa efêmera no perfil escolhido. Nenhum login ou mudança de conta."""

import asyncio
import os
import re
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from core.desktop_rpc import DesktopError, connect
from core.usage_rpc import UsageRPC, clean_environment, profile_path, run_profile

PROVIDER = "openai"
CLOSE_EDITORS = ("Feche o Codex Desktop e a extensão do Codex no VS Code antes de enviar. "
                 "Mantenha esta conversa fechada nos outros clientes até o fim. "
                 "Depois use /refresh e confirme novamente.")


def canonical_id(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


# O proxy não enxerga a memória de outro servidor stdio. Consultar apenas a presença
# dos editores e de comandos de retomada por ID. Não capturar linhas de comando em logs.
_EDITOR_CHECK = r"""
$ErrorActionPreference = 'Stop'
$clients = Get-CimInstance Win32_Process -Filter "Name='codex.exe' OR Name='codex-x86_64-pc-windows-msvc.exe'"
foreach ($client in $clients) {
    if ($client.ProcessId -eq [int]$env:TELECODE_CHILD) { continue }
    $line = $client.CommandLine
    if (-not $line) { exit 3 }
    if ($line -match '(?:^|\s)app-server(?:\s|$)' -and
        $line -notmatch '\sapp-server\s+(daemon|proxy)(?:\s|$)' -and
        $line -notmatch '\s--managed-daemon(?:\s|$)' -and
        ($line -notmatch '\s--stdio\s+-c\s+.*cli_auth_credentials_store.*keyring' -or
         $line -match 'features\.shell_tool=false')) { exit 2 }
    if ($line -match '\sresume\s' -and $line.Contains($env:TELECODE_THREAD)) { exit 2 }
}
exit 0
"""


def check_editors(tid, child):
    if os.name != "nt" or not canonical_id(tid):
        raise DesktopError("Identificação do histórico ou sistema incompatível.")
    environment = clean_environment()
    environment.update(TELECODE_CHILD=str(child), TELECODE_THREAD=tid)
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", _EDITOR_CHECK],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=environment, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode == 2:
        raise DesktopError(CLOSE_EDITORS)
    if result.returncode:
        raise DesktopError("Não foi possível confirmar que os editores estão fechados.")


async def check_handoff(tid, rpc):
    await asyncio.to_thread(check_editors, tid, rpc.process.pid)
    control = Path.home() / ".codex/app-server-control/app-server-control.sock"
    if not control.exists():
        return
    async with connect(allow_input=False) as proxy:
        cursor, seen = None, set()
        while True:
            page = await proxy.call("thread/loaded/list", {"cursor": cursor, "limit": 100})
            if tid in page["data"]:
                raise DesktopError("Conversa carregada no servidor local. Libere-a no PC e use /refresh.")
            cursor = page.get("nextCursor")
            if not cursor:
                return
            if cursor in seen:
                raise DesktopError("Não foi possível conferir as conversas carregadas.")
            seen.add(cursor)


def original_file(thread, home):
    tid = thread["id"]
    path = Path(thread.get("path") or "")
    if (not canonical_id(tid) or not path.is_absolute() or not path.is_file()
            or thread.get("historyMode") != "paginated" or thread.get("attachedToThreadId")
            or thread.get("ephemeral") or thread.get("parentThreadId")
            or thread.get("modelProvider") != PROVIDER
            or not thread.get("sessionId") or not path.name.endswith(f"-{tid}.jsonl")):
        raise DesktopError("Este histórico não permite execução independente com segurança.")
    # O servidor pode devolver o prefixo de caminho longo do Windows após retomar.
    expected = home / "sessions"
    folders = path.parent.parts[-3:]
    if (len(folders) != 3 or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(folders))
            or not path.parents[3].samefile(expected)):
        raise DesktopError("O arquivo da conversa está fora do histórico original.")
    target = expected.joinpath(*folders, path.name)
    if target.resolve() != target or not target.samefile(path):
        raise DesktopError("O arquivo da conversa foi redirecionado.")
    return target


class ConversationRPC(UsageRPC):
    """Sem método genérico de escrita. Uma retomada e um turno por processo."""

    bound = None
    started = False

    def response_error(self, method):
        if method == "thread/resume":
            return DesktopError("O Codex recusou a retomada. Verifique a conta de origem e o projeto.")
        return DesktopError("O Codex não confirmou a operação nessa conta.")

    async def call(self, method, params):
        if method in ("thread/list", "thread/read", "thread/turns/list", "thread/queue/list"):
            if self.bound and params.get("threadId") != self.bound:
                raise DesktopError("Conversa diferente da retomada.")
            return await self._request(method, params)
        return await super().call(method, params)

    async def resume(self, thread, project):
        if self.bound:
            raise DesktopError("Já existe uma conversa nesta execução.")
        target = original_file(thread, Path.home() / ".codex")
        tid = thread["id"]
        self.bound = tid
        result = await self._request("thread/resume", {
            "threadId": tid, "excludeTurns": True, "cwd": str(project),
            "sandbox": "read-only", "approvalPolicy": "on-request",
        })
        resumed = result["thread"]
        if (any(resumed.get(k) != thread.get(k) for k in ("id", "sessionId", "modelProvider", "historyMode"))
                or not target.samefile(resumed["path"]) or not project.samefile(resumed["cwd"])
                or not project.samefile(result["cwd"]) or result["modelProvider"] != PROVIDER
                or result["sandbox"]["type"] != "readOnly" or result["approvalPolicy"] != "on-request"
                or resumed["status"].get("type") != "idle" or resumed.get("canAcceptDirectInput") is not True):
            raise DesktopError("A retomada mudou de conversa, projeto ou permissões.")
        self.ready = True

    async def start_turn(self, tid, client_id, text):
        if (not getattr(self, "ready", False) or self.bound != tid or self.started
                or not canonical_id(client_id) or not isinstance(text, str) or not text.strip()):
            raise DesktopError("Envio inválido para esta sessão.")
        self.started = True
        result = await self._request("turn/start", {
            "threadId": tid, "clientUserMessageId": client_id,
            "input": [{"type": "text", "text": text}], "environments": [],
        })
        turn_id = result["turn"]["id"]
        if not turn_id:
            raise DesktopError("Turno sem confirmação. Confira /status.")
        return turn_id

    async def completed(self, turn_id):
        while True:
            event = await self._receive()
            if event.get("method") == "account/updated":
                raise DesktopError("A sessão mudou durante a execução.")
            if event.get("method") == "turn/completed":
                params = event["params"]
                if params["threadId"] != self.bound or params["turn"]["id"] != turn_id:
                    raise DesktopError("A resposta pertence a outro turno.")
                return params["turn"]["status"]


@asynccontextmanager
async def conversation_connection(profile_id):
    home = profile_path(profile_id)
    if not home.is_dir():
        raise DesktopError("Perfil indisponível. Reconecte a conta e autorize novamente.")
    async with run_profile(home, ConversationRPC, conversation=True) as client:
        yield client
