"""Vínculos de contas nativas do Codex. Sem ler arquivos de autenticação."""

import hashlib
import json
from dataclasses import dataclass, field

from core.access_key import AccessGate
from core.desktop_rpc import DesktopError, connect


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
    return Login(old, json.dumps([user, workspace]), hashlib.sha256(sid.encode()).hexdigest())


@dataclass(frozen=True, repr=False)
class Profile:
    tags: tuple
    active: str
    session: str

    @property
    def number(self):
        return self.tags.index(self.active) + 1 if self.active in self.tags else None

    @property
    def stamp(self):
        return (self.active, self.session)


async def profile(gate, user_id, rpc):
    account = await login(rpc)
    try:
        tags, active = gate.desktop_accounts(user_id, account.fingerprint)
    except ValueError:
        raise DesktopError("Pareamento revogado. Confira no PC.") from None
    if not tags:
        raise DesktopError("Valide a conta original no PC com o cadastro local.")
    return Profile(tags, active, account.session)


async def pair_desktop(user_id):
    gate = AccessGate()
    async with connect() as rpc:
        account = await login(rpc)
        gate.pair(user_id, desktop_identity=account.legacy)
        gate.register_account(user_id, account.fingerprint, account.legacy, original_only=True)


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
        print("Verifique se coincide com o Desktop. A autorização libera leitura e envio confirmado.")
        if input("Para autorizar essa conta, digite AUTORIZAR: ").strip() != "AUTORIZAR":
            raise DesktopError("Cadastro cancelado.")
    async with connect() as rpc:
        if first != await login(rpc):
            raise DesktopError("O login mudou durante a confirmação.")
        try:
            return gate.register_account(user_id, first.fingerprint, first.legacy, original_only=original_only)
        except ValueError as exc:
            raise DesktopError(str(exc)) from None
