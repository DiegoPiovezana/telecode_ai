"""Consulta paralela das cotas do Codex sem mudar o login do Desktop."""

import asyncio
import logging
import math
import time
from datetime import datetime

from core.desktop_profiles import login, workspace_label
from core.desktop_rpc import DesktopError, connect
from core.login_clipboard import COPY_SECONDS
from core.usage_profiles import checked_limits, codex_bucket, identify, list_accounts, scope_for, verify_scope
from core.usage_rpc import LoginRequired, login_destinations, profile_connection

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
                    results[tag] = (identity.workspace_type, format_limits(data, time.time()))
        except LoginRequired:
            results[tag] = (None, "Sessão expirada. Reconecte este espaço no PC.")
        except TimeoutError:
            results[tag] = (None, "A consulta demorou demais. Tente atualizar.")
        except Exception as exc:
            logger.warning("Leitura de limites indisponível (%s)", type(exc).__name__)
            results[tag] = (None, "Limites indisponíveis. Confira a sessão no PC.")

    tasks = [read(account) for account in accounts if account.profile_id]
    if missing:
        tasks.append(read())  # O proxy pode atender no máximo um espaço autorizado.
    await asyncio.gather(*tasks)
    if accounts != list_accounts(gate, owner, scope, root):
        raise DesktopError("A lista de contas mudou. Consulte /usage novamente.")
    blocks = []
    for index, account in enumerate(accounts, 1):
        kind, details = results.get(account.tag, (None, "Conecte este espaço no PC para consultar."))
        alias = (nicknames or {}).get(account.tag)
        name = alias or f"Conta {index}"
        origin = "Sessão de limites" if account.profile_id else "Servidor de conversas"
        if account.profile_id and (project_ref not in account.projects if project_ref else not account.number):
            origin += " · Só limites"
        blocks.append(f"{name} · {workspace_label(kind or account.kind)}\n{origin}\n{details}")
    return blocks or ["Nenhum espaço conectado. Adicione uma conta no PC."]


async def local_usage(*, add=False):
    from core.access_key import AccessGate
    from core.telegram_settings import names, registered_name
    from core.usage_profiles import enroll

    gate = AccessGate()
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    if add:
        options = list(login_destinations().items())
        for number, (_, title) in enumerate(options, 1):
            print(f"{number} · {title}")
        choice = input("Escolha o destino do login (Enter para o primeiro, C para cancelar) ").strip() or "1"
        if choice not in {str(i) for i in range(1, len(options) + 1)}:
            raise DesktopError("Cadastro cancelado.")
        destination = options[int(choice) - 1][0]
        if destination == "copy":
            print("Outros aplicativos podem ler a área de transferência. Não compartilhe o link.")
            if input("Substituir a cópia atual pelo link privado? [s/N] ").strip().casefold() != "s":
                raise DesktopError("Cadastro cancelado.")

        async def copied():
            print(f"Link copiado. Cole em uma janela privada deste PC em até {COPY_SECONDS} segundos.")

        print("Conclua o login no navegador e escolha o espaço desejado.")
        tag, kind = await enroll(gate, owner, scope, destination=destination, on_copied=copied)
        print(f"Conta conectada para consultas · {registered_name(gate, owner, scope, tag)} · {workspace_label(kind)}")
    else:
        print("\n\n".join(await collect_usage(gate, owner, scope, nicknames=names(gate, owner))))
