"""Configuração de nomes, separada do fluxo de texto das conversas."""

import time
from dataclasses import replace

from bot.desktop_ui import ACCOUNTS, HOME
from bot.private_menu import refresh_pin
from core.desktop_profiles import workspace_label
from core.desktop_rpc import DesktopError
from core.telegram_settings import names, rename
from core.usage_profiles import account_emails, list_accounts, scope_for, verify_scope

PAGE_SIZE = 7
EDIT_SECONDS = 300


def account_tools(service, owner):
    try:
        scope = scope_for(service.gate, owner)
    except DesktopError:
        return []
    return [("➕ Adicionar conta", ("login_options", scope)), ("✏️ Apelidos", ("aliases",))]


async def show_aliases(update, context, panel, page=0):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    scope = scope_for(service.gate, owner)
    rows = list_accounts(service.gate, owner, scope)
    labels = names(service.gate, owner)
    last = max(0, (len(rows) - 1) // PAGE_SIZE)
    page = min(last, page)
    buttons = []
    for i, row in enumerate(rows[page * PAGE_SIZE: (page + 1) * PAGE_SIZE], page * PAGE_SIZE + 1):
        label = labels.get(row.tag, f"Conta {i}")
        title = f"{label} · {workspace_label(row.kind)}"
        buttons.append((title[:64], ("alias_edit", scope, row)))
    if page:
        buttons.append(("Anteriores", ("aliases", page - 1)))
    if page < last:
        buttons.append(("Próximas", ("aliases", page + 1)))
    buttons.extend([ACCOUNTS, HOME])
    notice = ("Escolha uma conta para definir, alterar ou remover o nome curto." if rows
              else "Cadastre uma conta em /accounts para escolher um nome curto.")
    await panel(update, context, "✏️ Apelidos das contas\n\n" + notice, buttons)


async def start_alias(update, context, panel, scope, row):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    verify_scope(service.gate, owner, scope)
    rows = list_accounts(service.gate, owner, scope)
    if row not in rows:
        raise DesktopError("O cadastro mudou. Abra /accounts novamente.")
    emails = await account_emails(service.gate, owner, scope, rows, {row.tag},
                                  active=row.tag, desktop=service.connector)
    verify_scope(service.gate, owner, scope)
    alias = names(service.gate, owner).get(row.tag)
    buttons = [("Cancelar", ("aliases",))]
    if alias:
        buttons.insert(0, ("Remover apelido", ("alias_remove", scope, row)))
    await panel(update, context, "✏️ Apelido da conta\n\n"
                f"📧 {emails.get(row.tag) or 'E-mail indisponível'}\n"
                f"👤 Tipo · {workspace_label(row.kind)}\n"
                f"🏷️ Apelido atual · {alias or 'Sem apelido'}"
                "\n\nDigite o novo apelido em até 5 minutos. Use de 1 a 20 caracteres, começando com uma letra."
                "\n\nEssa resposta não será enviada ao Codex.", buttons)
    context.user_data["editing_alias"] = scope, row, time.monotonic() + EDIT_SECONDS


async def finish_alias(update, context, panel, scope, row, text=None):
    service = context.bot_data["desktop"]
    owner = update.effective_user.id
    try:
        alias = rename(service.gate, owner, scope, row, text)
    except DesktopError as exc:
        await panel(update, context, f"⚠️ Apelido não alterado\n\n{exc}",
                    [("Escolher conta", ("aliases",)), ACCOUNTS])
        return
    selected = getattr(service, "route", None)
    if selected and selected.tag == row.tag:
        service.route = replace(selected, nickname=alias)
    await refresh_pin(context, owner)
    status = f"✅ Apelido salvo\n\n👤 {alias}" if alias else "✅ Apelido removido\n\n👤 Nome padrão"
    await panel(update, context, f"{status} · {workspace_label(row.kind)}",
                [("✏️ Outros apelidos", ("aliases",)), ACCOUNTS, HOME])
