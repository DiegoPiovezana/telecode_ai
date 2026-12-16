"""Visão transitória das origens de um tópico, sem copiar históricos."""
import json
import os
from pathlib import Path

from core.desktop_rpc import DesktopError, canonical_id

ERROR = "Não foi possível confirmar a integridade dos arquivos de origem. Envio bloqueado."


class SourceError(DesktopError):
    """Diagnóstico seguro, sem caminhos nem conteúdo da conversa."""


def require(condition):
    if not condition:
        raise SourceError(ERROR)


def header(path, project):
    if path.suffix == ".zst":
        from compression import zstd
        stream = zstd.open(path, "rb")
    else:
        stream = path.open("rb")
    with stream:
        line = stream.readline(4 * 1024 * 1024)
    require(line.endswith(b"\n"))
    record = json.loads(line)
    data = record["payload"]
    require(record["type"] == "session_meta" and canonical_id(data["id"])
            and project.samefile(data["cwd"]))
    return data


def find(root, uid):
    require(canonical_id(uid))
    candidates = [p for folder, prefix in (("sessions", "*/*/*/"), ("archived_sessions", ""))
                  for p in (root / folder).glob(prefix + "rollout-*" + uid + ".jsonl*")
                  if p.name.endswith((uid + ".jsonl", uid + ".jsonl.zst"))]
    if not candidates:
        raise SourceError("Falta um arquivo de origem. Aguarde a sincronização e use /refresh.")
    if len(candidates) != 1:
        raise SourceError("Há mais de um arquivo para a mesma origem. Envio bloqueado.")
    path = candidates[0]
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1)
    return path


def expose(stack, home, root, target, tid, project):
    # Um handle aberto sem FILE_SHARE_WRITE impede escrita por qualquer nome.
    # DELETE_ON_CLOSE remove apenas o nome temporário, inclusive se o bot cair.
    import _winapi
    from core.conversation_lock import writer_in_use

    require(root.resolve() == root and home.resolve() == home and root != home)
    data = header(target, project)
    require(data["id"] == tid)
    # Um histórico segmentado pode retornar ao arquivo inicial, cujo ID é o
    # da própria conversa. Detectar ciclos pelo ID do arquivo em cada etapa.
    stem = target.name.removesuffix(".jsonl")
    current = stem[-36:]
    require(canonical_id(current) and (stem.endswith("-" + tid)
            or stem.endswith("-" + tid + "_" + current)))
    seen, links = {current}, []
    while (base := data.get("history_base")) is not None:
        uid = base.get("rollout_id") or base["thread_id"]
        require(uid not in seen and len(seen) < 64 and base["end_byte_offset"] > 0)
        seen.add(uid)
        path = find(root, uid)
        guard = _winapi.CreateFile(str(path), 0x80000000, 5, 0, 3, 0, 0)
        stack.callback(_winapi.CloseHandle, guard)
        data = header(path, project)
        name = path.name.removesuffix(".zst").removesuffix(".jsonl")
        require((data["id"] == uid and name.endswith("-" + uid))
                or name.endswith("-" + data["id"] + "_" + uid))
        require(not target.samefile(path))
        # A trava é por conversa, inclusive nos segmentos anteriores dela.
        # Apenas a origem compactada do próprio alvo pode ser lida sob essa
        # trava. O handle continua negando escrita e resume verifica o alvo.
        own_segment = (current != tid and data["id"] == tid and path.suffix == ".zst")
        if not own_segment and writer_in_use(data["id"]):
            raise SourceError("O PC está usando uma origem do histórico. Aguarde a liberação ou use /acompanhar.")
        require(path.suffix == ".zst" or path.stat().st_size >= base["end_byte_offset"])
        for folder in (home / "sessions", home / "archived_sessions"):
            require(folder.resolve() == folder and not any(folder.rglob("*" + uid + ".jsonl*")))
        link = home / path.relative_to(root)
        require(link.parent.resolve() == link.parent)
        link.parent.mkdir(parents=True, exist_ok=True)
        require(link.parent.resolve(strict=True) == link.parent)
        os.link(path, link)
        try:
            handle = _winapi.CreateFile(str(link), 0x80010000, 5, 0, 3, 0x04000000, 0)
        except BaseException:
            if link.samefile(path):
                link.unlink()
            raise
        stack.callback(_winapi.CloseHandle, handle)
        links.append((path, link, path.stat()))
    verify(links)
    return links


def verify(links):
    for path, link, info in links:
        current = path.stat()
        require(path.resolve() == path and link.resolve() == link and link.samefile(path)
                and current.st_nlink == 2 and os.path.samestat(info, current)
                and current.st_size == info.st_size and current.st_mtime_ns == info.st_mtime_ns)
