"""Vínculos de contas nativas do Codex. Sem ler arquivos de autenticação."""

import hashlib
import json
import re
from dataclasses import dataclass, field

from core.access_key import AccessGate, WORKSPACE_TYPES, mask_email
from core.desktop_rpc import DesktopError, connect


def workspace_type(plan, kind=None):
    """O plano do workspace selecionado vem de account/read. Não inferir pelo e-mail ou nome."""
    if isinstance(plan, str):
        plan = plan.casefold()
    if plan in ("free", "go", "plus", "pro", "prolite", "promax"):
        category = "personal"
    elif plan in ("business", "team", "self_serve_business_prolite", "self_serve_business_usage_based"):
        category = "business"
    elif plan in ("enterprise", "enterprise_cbp_automation", "enterprise_cbp_usage_based"):
        category = "enterprise"
    elif plan in ("edu", "edu_plus", "edu_pro"):
        category = "education"
    elif plan in ("ent26", "hc_consumption", "law", "finserv", "sci", "sci_plus"):
        category = "organization"
    else:
        return {"personal": "personal", "workspace": "organization"}.get(kind) if isinstance(kind, str) else None
    if kind in ("personal", "workspace") and (kind == "personal") != (category == "personal"):
        return None
    return category


def workspace_label(category):
    return WORKSPACE_TYPES.get(category, "Tipo indisponível")


def legacy_identity(account):
    email = account.get("email")
    if account.get("type") != "chatgpt" or not email:
        raise DesktopError("Confirme o login do ChatGPT no computador.")
    return json.dumps([email.strip().casefold(), account.get("workspaceName"),
                       account.get("accountId"), account.get("workspaceId")])


@dataclass(frozen=True, repr=False)
class Login:
    legacy: str = field(repr=False)
    fingerprint: str
    session: str
    workspace_type: str | None

    @property
    def label(self):
        return mask_email(json.loads(self.legacy)[0])

    @property
    def display_email(self):
        """Somente para /accounts. Recusar endereços mascarados ou com texto adicional."""
        email = json.loads(self.legacy)[0]
        if (self.label and len(email) <= 254
                and re.fullmatch(r"[\w.!#$%&'+/=?^`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", email)):
            return email
        return None


async def login(rpc):
    info = await rpc.call("account/read", {"refreshToken": False})
    old = legacy_identity(info.get("account") or {})
    user = info.get("userId")
    workspace = (info.get("workspaceRouting") or {}).get("chatgptAccountId")
    sessions = await rpc.call("accountSession/list", {"refreshWorkspaceMetadata": False})
    active = [s for s in sessions["sessions"] if s.get("isActive") is True]
    sid = sessions.get("activeSessionId")
    if (not user or not workspace or not sid or len(active) != 1 or active[0].get("sessionId") != sid
            or active[0].get("userId") != user or active[0].get("selectedWorkspaceAccountId") != workspace):
        raise DesktopError("O Codex não confirmou o mesmo login e workspace. Verifique no PC.")
    matches = [w for w in active[0].get("workspaces") or [] if w.get("accountId") == workspace]
    kind = matches[0].get("kind") if len(matches) == 1 else None
    category = workspace_type(info["account"].get("planType"), kind)
    return Login(old, json.dumps([user, workspace]), hashlib.sha256(sid.encode()).hexdigest(), category)


@dataclass(frozen=True, repr=False)
class Profile:
    tags: tuple
    active: str
    session: str
    workspace_type: str | None
    entries: tuple[tuple[str | None, str | None], ...] = field(default=(), compare=False)

    @property
    def number(self):
        return self.tags.index(self.active) + 1 if self.active in self.tags else None

    @property
    def stamp(self):
        return (self.active, self.session)


async def profile(gate, user_id, rpc, *, include_labels=False):
    account = await login(rpc)
    try:
        tags, active = gate.desktop_accounts(user_id, account.fingerprint)
        entries = ()
        if include_labels:
            kinds = gate.desktop_workspace_types(user_id)
            entries = tuple((account.display_email, account.workspace_type) if tag == active
                            else (None, kinds.get(tag)) for tag in tags)
    except ValueError:
        raise DesktopError("Pareamento revogado. Confira no PC.") from None
    if not tags:
        raise DesktopError("Valide a conta original no PC com o cadastro local.")
    return Profile(tags, active, account.session, account.workspace_type, entries)


async def pair_desktop(user_id):
    gate = AccessGate()
    async with connect() as rpc:
        account = await login(rpc)
        gate.pair(user_id, desktop_identity=account.legacy)
        gate.register_account(user_id, account.fingerprint, account.legacy,
                              original_only=True, label=account.label, workspace_type=account.workspace_type)


async def register_local(*, original_only=False):
    """Apenas no PC. O Telegram não pode cadastrar um novo login."""
    gate = AccessGate()
    user_id = gate.paired_user_id()
    if not user_id:
        raise DesktopError("Faça o pareamento no PC primeiro.")
    async with connect() as rpc:
        first = await login(rpc)
    if not original_only:
        email, workspace, *_ = json.loads(first.legacy)
        print("Conta informada pelo servidor local do Codex", email, workspace or "")
        print("Espaço de trabalho ·", workspace_label(first.workspace_type))
        print("Verifique se coincide com o Desktop. A autorização libera leitura e envio confirmado.")
        if input("Para autorizar essa conta, digite AUTORIZAR: ").strip() != "AUTORIZAR":
            raise DesktopError("Cadastro cancelado.")
    async with connect() as rpc:
        if first != await login(rpc):
            raise DesktopError("O login mudou durante a confirmação.")
        try:
            return gate.register_account(user_id, first.fingerprint, first.legacy,
                                         original_only=original_only, label=first.label,
                                         workspace_type=first.workspace_type)
        except ValueError as exc:
            raise DesktopError(str(exc)) from None
