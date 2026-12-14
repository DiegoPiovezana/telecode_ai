"""Administração local do painel Windows. Nunca devolve provas ou credenciais à janela."""
import asyncio
from pathlib import Path
import secrets
import time
from types import SimpleNamespace

from telegram import Bot
from bot.forum import Forum, inspect_group, title_forum
from bot.selection import account_proof, snapshot, forget_route
from core.account_desktop import AccountDesktop
from core.conversation_routes import project_key
from core.desktop_profiles import workspace_label
from core.desktop_usage import collect_usage
from core.telegram_settings import preferences, rename, set_switch, save_selection
from core.usage_profiles import (confirm_at_pc, enroll, list_accounts, read_catalog,
                                 registration_lock, scope_for, verify_scope, write_catalog)
from core.usage_rpc import login_destinations, retire_profile


class PanelError(Exception):
    pass


def require(condition, message="Os dados mudaram. Atualize o painel e tente novamente."):
    if not condition:
        raise PanelError(message)


async def manage(req):
    data = req["options"]
    action = data["op"]
    project = Path(req["project"])
    key = project_key(project)
    enabled = req.get("input") is True
    service = AccountDesktop(project, enabled)
    gate = service.gate
    owner = gate.paired_user_id()
    scope = scope_for(gate, owner)
    prefs = preferences(gate, owner, scope)
    routes = service.routes(owner)
    accounts = list_accounts(gate, owner, scope)
    group = prefs.get("forum")
    foreign = group and group["project"] != key
    topics = group["topics"] if group and not foreign else {}
    selected = prefs.get("selection") or {}
    auto = key in prefs.get("auto_switch", [])
    restoring = prefs.get("auto_restore", True)
    # Identificadores opacos e descartáveis. Uma posição da lista nunca identifica a conta.
    revision = gate.usage_catalog_proof(owner, "windows:v1:" + scope,
        [key, enabled, auto, restoring, selected, prefs["names"], read_catalog(gate, owner, scope),
         [a.tag for a in accounts], group])
    ids = {account_proof(service, owner, scope, r): r for r in routes}
    if action == "panel":
        rows = []
        for i, a in enumerate(accounts, 1):
            route = next((r for r in routes if r.tag == a.tag), None)
            rows.append(dict(id=account_proof(service, owner, scope, route) if route else "",
                             name=prefs["names"].get(a.tag, f"Conta {i}"),
                             kind=workspace_label(a.kind), label=a.label or "E-mail indisponível",
                             active=bool(route and route.granted and selected.get("account") ==
                                         account_proof(service, owner, scope, route)),
                             granted=bool(route and route.granted)))
        return dict(revision=revision, rows=rows, linked=bool(group and not foreign),
                    other=bool(foreign), automatic=auto, restoring=restoring,
                    group=str(group["chat"]) if group and not foreign else "",
                    browsers=[dict(id=k, name=v) for k, v in login_destinations().items()],
                    topics=[dict(id=k, name="Tópico " + k + " · " +
                                 (ids[row["saved"]["account"]].name if row["saved"]["account"] in ids
                                  else "Conta indisponível")) for k, row in topics.items()])
    require(data.get("revision") == revision)
    if action == "limits":
        blocks = await collect_usage(gate, owner, scope, project_ref=key, nicknames=prefs["names"])
        require(accounts == list_accounts(gate, owner, scope))
        verify_scope(gate, owner, scope)
        return dict(limits=["\n".join(b.splitlines()[2:]) for b in blocks])
    require(not service.outbox.busy(), "Há um envio pendente. Conclua-o antes de alterar o cadastro.")
    route = ids.get(data.get("account"))
    value = data.get("value", "")
    if action == "add":
        require(value in login_destinations())
        await enroll(gate, owner, scope, destination=value, confirm_local=True)
    elif action == "select":
        require(enabled and restoring and route and route.granted,
                "A seleção requer envio autorizado e retomada automática.")
        await service.choose(owner, route)
        view = None
        if selected.get("thread_id"):
            view, _, _, _ = await service.history(owner, selected["thread_id"], structured=True)
        saved = snapshot(service, owner, scope, view)
        require(saved and saved["thread_id"] == selected.get("thread_id") and
                saved["tree"] == selected.get("tree"),
                "A conversa original não foi confirmada. Seleção mantida.")
        require((preferences(gate, owner, scope).get("selection") or {}) == selected)
        save_selection(gate, owner, scope, saved)
    elif action == "switch":
        require(enabled)
        set_switch(gate, owner, scope, key, not auto)
    elif action in ("rename", "permission", "remove"):
        require(route)
        linked = any(t["saved"]["account"] == data["account"] for t in (group or {}).get("topics", {}).values())
        if action == "rename":
            with registration_lock():
                row = next(a for a in accounts if a.tag == route.tag)
                rename(gate, owner, scope, row, value.strip() or None)
        elif action == "permission":
            require(enabled or route.granted)
            await service.permission(owner, route, not route.granted)
            if route.granted:
                forget_route(service, owner, route)
        else:
            require(not linked, "Troque a conta dos tópicos vinculados ou desvincule-os primeiro.")
            with registration_lock():
                records = read_catalog(gate, owner, scope)
                item = records[route.tag]
                require(not item.get("projects"), "Revogue a autorização de envio em cada projeto antes de remover.")
                require(item["profile"] == route.profile_id)
                require(not any(r["profile"] == item["profile"] for k, r in records.items() if k != route.tag))
                del records[route.tag]
                write_catalog(gate, owner, scope, records)
                if not await retire_profile(route.profile_id):
                    return dict(message="Cadastro removido. O encerramento da sessão isolada não foi confirmado.")
    elif action == "chats":
        require(enabled and route and route.granted)
        await service.choose(owner, route)
        chats, cursor = await service.chats(owner, value or None)
        return dict(chats=[dict(id=tid, name=title_forum(name)) for tid, name in chats], cursor=cursor or "")
    else:
        require(not foreign, "O grupo pertence a outro projeto.")
        forum = Forum(None, service)
        current = forum.load(owner)
        if action == "unlink":
            require(current)
            forum.remove(owner)
        elif action == "detach":
            require(current and value in topics)
            forum.save(owner, dict(current, topics={k: v for k, v in topics.items() if k != value}))
        elif action == "group":
            require(enabled and not current and value.startswith("-100") and value[1:].isdigit(),
                    "Informe o ID do supergrupo privado, começando por -100.")
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                chat = int(value)
                name = await inspect_group(bot, owner, chat)
                forum.request = (time.monotonic(), chat, None, name, secrets.token_hex(8))
                await forum.authorize_group(owner, forum.request)
        elif action in ("create", "change", "attach"):
            require(enabled and current and route and route.granted and restoring,
                    "Confira o grupo, a autorização de envio e a retomada automática.")
            require(action != "change" or value in topics)
            old = topics.get(value) if action == "change" else None
            tid = old["saved"]["thread_id"] if old else data["thread"]
            await service.choose(owner, route)
            view, name, _, _ = await service.history(owner, tid, structured=True)
            context = SimpleNamespace(user_data=dict(link=view, selected=tid))
            expected = forum.selection(owner, context)
            title = title_forum(name)
            topic = None
            if action != "create":
                require(value.isascii() and value.isdigit() and 1 < int(value) < 2**31,
                        "Informe o número do tópico, exceto o Geral.")
                topic = int(value)
                require(old or str(topic) not in topics)
            async with Bot(req["token"]) as bot:
                forum.bot = bot
                group_name = await inspect_group(bot, owner, current["chat"])
                notice = (f"Grupo · {group_name} ({current['chat']})\nTópico · {topic or 'Novo'}\n"
                          f"Conversa · {title}\nConta · {route.title} · {route.label}\n\n"
                          "O título e os limites ficarão visíveis no grupo. Cada envio confirmado poderá "
                          "compartilhar o contexto original com essa conta. Continuar?")
                require(await asyncio.to_thread(confirm_at_pc, notice, "Telecode AI · Vincular tópico"),
                        "Vínculo cancelado.")
                return dict(message=await forum.link(owner, context, current["key"], topic, expected,
                                                      title, old["version"] if old else None))
        else:
            raise PanelError("Ação desconhecida.")
    verify_scope(gate, owner, scope)
    return dict(message="Alteração salva.")
