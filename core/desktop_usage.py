"""Consulta paralela das cotas do Codex sem mudar o login do Desktop."""

import asyncio
import logging
import math
import time
from datetime import datetime

from core.desktop_profiles import login, workspace_label
from core.desktop_rpc import DesktopError, connect
from core.usage_profiles import checked_limits, codex_bucket, identify, list_accounts, scope_for, verify_scope
from core.usage_rpc import LoginRequired, profile_connection

logger = logging.getLogger(__name__)
MISSING = "indisponível"


def renewal(timestamp, now):
    if type(timestamp) is not int or not 0 < timestamp < 253402300800:
        return MISSING
    if timestamp <= now:
        return "aguardando atualização"
    minutes = math.ceil((timestamp - now) / 60)
    days, remaining = divmod(minutes, 1440)
    hours, minutes = divmod(remaining, 60)
    parts = [f"{amount}{unit}" for amount, unit in ((days, "d"), (hours, "h"), (minutes, "min")) if amount]
    try:
        local = datetime.fromtimestamp(timestamp).strftime("%d/%m %H:%M")
    except (OSError, OverflowError, ValueError):
        return MISSING
    return f"em {' '.join(parts)} ({local})"


def window_text(window, now):
    if not window:
        return MISSING
    used = window.get("usedPercent")
    available = MISSING
    if type(used) in (int, float) and 0 <= used < math.inf:
        available = f"{max(0, 100 - used):g}% disponível".replace(".", ",")
    when = renewal(window.get("resetsAt"), now)
    if when == "aguardando atualização":
        return when
    return f"{available} · renovação {when}"


def format_limits(data, now):
    bucket = codex_bucket(data)
    windows = {}
    for key in ("primary", "secondary"):
        item = bucket.get(key)
        if isinstance(item, dict) and type(item.get("windowDurationMins")) is int:
            windows[item["windowDurationMins"]] = item
    credits = data.get("rateLimitResetCredits")
    count = credits.get("availableCount") if isinstance(credits, dict) else None
    if type(count) is not int or count < 0:
        count = MISSING
    return "\n".join((
        "5h · " + window_text(windows.get(300), now),
        "Semanal · " + window_text(windows.get(10080), now),
        f"Resets bancados · {count}",
    ))


async def collect_usage(gate, owner, scope, *, desktop=connect, isolated=profile_connection,
                        root=None, timeout=25, project_ref=None, nicknames=None):
    accounts = list_accounts(gate, owner, scope, root)
    results = {}
    slots = asyncio.Semaphore(4)
    missing = {account.tag for account in accounts if not account.profile_id}

    async def read(account=None):
        tag = account.tag if account else None
        try:
            async with slots, asyncio.timeout(timeout):
                verify_scope(gate, owner, scope)
                channel = isolated(account.profile_id) if account else desktop(allow_input=False)
                async with channel as rpc:
                    identity = await login(rpc)
                    if not account:
                        tag = identify(gate, owner, identity)
                        if tag not in missing:
                            return
                    data = await checked_limits(rpc, gate, owner, scope, tag, identity)
                    results[tag] = (identity.label, identity.workspace_type, format_limits(data, time.time()))
        except LoginRequired:
            results[tag] = (None, None, "Sessão expirada. Reconecte este espaço no PC.")
        except TimeoutError:
            results[tag] = (None, None, "A consulta demorou demais. Tente atualizar.")
        except Exception as exc:
            logger.warning("Leitura de limites indisponível (%s)", type(exc).__name__)
            results[tag] = (None, None, "Limites indisponíveis. Confira a sessão no PC.")

    tasks = [read(account) for account in accounts if account.profile_id]
    if missing:
        tasks.append(read())  # O proxy pode atender no máximo um espaço autorizado.
    await asyncio.gather(*tasks)
    if accounts != list_accounts(gate, owner, scope, root):
        raise DesktopError("A lista de contas mudou. Consulte /usage novamente.")
    blocks = []
    for index, account in enumerate(accounts, 1):
        label, kind, details = results.get(account.tag, (None, None, "Conecte este espaço no PC para consultar."))
        alias = (nicknames or {}).get(account.tag)
        name = alias or (f"Conta {account.number}" if account.number else "Só limites")
        if project_ref and account.profile_id:
            name = (alias or f"Conta {index}") + ("" if project_ref in account.projects else " · Só limites")
        elif alias and not account.number:
            name += " · Só limites"
        mask = label or account.label or "E-mail indisponível"
        origin = "Sessão de limites" if account.profile_id else "Servidor de conversas"
        blocks.append(f"{name} · {workspace_label(kind or account.kind)} · {mask}\n{origin}\n{details}")
    return blocks or ["Nenhum espaço conectado. Adicione uma conta no PC."]


async def local_usage(*, add=False):
    from core.access_key import AccessGate
    from core.usage_profiles import enroll

    gate = AccessGate()
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    if add:
        print("Conclua o login no navegador privado do PC e escolha o espaço desejado.")
        label, kind = await enroll(gate, owner, scope)
        print(f"Conta conectada para consultas · {workspace_label(kind)} · {label}")
    else:
        print("\n\n".join(await collect_usage(gate, owner, scope)))
