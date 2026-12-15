"""Entidades nativas do Telegram, sem entregar texto dinâmico a um interpretador de marcação."""

import re
from dataclasses import dataclass
from itertools import chain

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity
from telegram.error import BadRequest

from core.desktop import check_visible
from core.telegram_settings import copy_allowed

HOME = ("🏠 Menu principal", ("home",))
CHATS = ("💬 Conversas", ("list", None))
ACCOUNTS = ("👤 Contas", ("accounts",))
USAGE = ("📊 Limites", ("usage",))
HELP = ("❔ Ajuda", ("help",))
PRIVACY = ("🔐 Permissões", ("privacy",))

# Somente destinos sem parâmetros ou efeitos de escrita. O bot consulta os
# dados atuais ao abrir a tela, inclusive depois de um reinício.
NAV = {
    "accounts_alpha": ("order", "accounts", False), "accounts_rank": ("order", "accounts", True),
    "usage_alpha": ("order", "usage", False), "usage_rank": ("order", "usage", True),
    "topics": ("topics",), "home": ("home",), "chats": ("list", None), "accounts": ("accounts",),
    "changes": ("changes",), "charts": ("charts",), "usage": ("usage",), "help": ("help",), "current": ("current",),
    "aliases": ("aliases",), "status": ("active_status",), "privacy": ("privacy",),
}


def ordering(data, scope):
    saved = data.get("account_order")
    return saved[1] if saved and saved[0] == scope else True


def order_button(priority, menu):
    return ("🔤 Ordenar por apelido", menu + "_alpha") if priority else ("⚡ Prioridade de uso", menu + "_rank")


def account_summary(tags, limits):
    available = exhausted = 0
    for tag in tags:
        if status := limits.get(tag):
            short, week = status.remaining[:2]
            if short == 0 or week == 0:
                exhausted += 1
            elif short is not None and week is not None:
                available += 1
    unknown = len(tags) - available - exhausted
    summary = f"Total · {len(tags)}\n🟢 Disponíveis · {available}   🔴 Esgotadas · {exhausted}"
    if unknown:
        summary += f"\n⚪ Não verificadas · {unknown}"
    from core.capacity import compact
    return summary + ("\n" + compact(tags, limits) if limits else "")


def account_status(status):
    if not status:
        return "⚪ Disponibilidade não confirmada"
    return status.compact


def quick_keys(rows, prefix="nav"):
    return InlineKeyboardMarkup([[InlineKeyboardButton(text, callback_data=f"{prefix}:{key}")
                                  for text, key in row] for row in rows])


def _units(value):
    return len(value.encode("utf-16-le")) // 2


# Somente marcas de apresentação da resposta do Codex. Links, HTML,
# sublinhados em identificadores e toda a fala do usuário ficam literais.
_INLINE = re.compile(r"(?P<bold>\*\*[^*\n]+\*\*)|(?P<code>\x60[^\x60\n]+\x60)")


def _answer(value):
    lines = iter(value.splitlines(keepends=True))
    for line in lines:
        if re.fullmatch(r"\x60{3}[\w.+#-]*\s*", line):
            code = []
            for inner in lines:
                if re.fullmatch(r"\x60{3}\s*", inner):
                    yield "".join(code) or line + inner, MessageEntity.PRE
                    break
                code.append(inner)
            else:
                yield line + "".join(code), MessageEntity.PRE
            continue
        if re.match(r"#{1,6} ", line):
            yield line.split(" ", 1)[1], MessageEntity.BOLD
            continue
        pos = 0
        for token in _INLINE.finditer(line):
            yield line[pos:token.start()], None
            if token.lastgroup == "bold":
                yield token[0][2:-2], MessageEntity.BOLD
            else:
                yield token[0][1:-1], MessageEntity.CODE
            pos = token.end()
        yield line[pos:], None


@dataclass(frozen=True)
class Body:
    text: str
    spans: tuple


def body_pages(messages, limit=3300):
    """Páginas completas, inclusive quando a formatação cruza a troca de página."""
    if limit < 2:
        raise ValueError("A página precisa comportar um caractere Unicode.")
    pieces, spans, size = [], [], 0
    for index, (role, value) in enumerate(messages):
        prefix = "\n\n" if index else ""
        label = {"Você": "👤 Você", "Codex": "🤖 Codex"}.get(role, "")
        tokens = _answer(value) if role == "Codex" else [(value, None)]
        for piece, kind in chain([(prefix, None), (label, MessageEntity.BOLD),
                                  ("\n" if label else "", None)], tokens):
            pos = 0
            while pos < len(piece):
                start, offset = pos, size
                while pos < len(piece):
                    units = 2 if ord(piece[pos]) > 0xFFFF else 1
                    if size + units > limit:
                        break
                    size += units
                    pos += 1
                if pos > start:
                    pieces.append(piece[start:pos])
                    if kind and spans and spans[-1][0] == kind and spans[-1][2] == offset:
                        spans[-1] = (kind, spans[-1][1], size)
                    elif kind and len(spans) < 85:
                        spans.append((kind, offset, size))
                if pos < len(piece) or size == limit:
                    yield Body(check_visible("".join(pieces)), tuple(spans))
                    pieces, spans, size = [], [], 0
    if pieces:
        yield Body(check_visible("".join(pieces)), tuple(spans))


def styled(text, *, body=None):
    """Os offsets do Telegram são unidades UTF-16. Conteúdo do usuário permanece literal."""
    entities = []
    header = text if body is None else text[:text.rindex(body.text)]
    offset = 0
    for i, raw in enumerate(header.splitlines(keepends=True)):
        line = raw.rstrip("\r\n")
        if line:
            kind = None
            if i == 0 or line.startswith(("🟢", "🔴", "🟠", "🔒", "⚪", "✅", "👤", "📌", "🟣", "👥", "🔹", "💬", "📋")):
                kind = MessageEntity.BOLD
            elif line.startswith(("📁", "🕒", "📖", "🗂", "Parte ", "Projeto ·", "Conversa ·")):
                kind = MessageEntity.ITALIC
            if kind:
                entities.append(MessageEntity(kind, offset, _units(line)))
            elif line.startswith(("⏳ ", "📆 ", "🎟 ")):
                label = line.split(" · ", 1)[0]
                entities.append(MessageEntity(MessageEntity.BOLD, offset, _units(label)))
        offset += _units(raw)
    if body is not None:
        entities.extend(MessageEntity(kind, offset + start, end - start) for kind, start, end in body.spans)
    return dict(entities=entities, parse_mode=None, disable_web_page_preview=True)


async def edit(message, text, *, gate, owner, body=None, **kwargs):
    # A permissão pode mudar enquanto o Codex ou uma confirmação no PC está em andamento.
    protect = not copy_allowed(gate, owner)
    if bool(getattr(message, "has_protected_content", None)) != protect:
        return await message.reply_text(text, protect_content=protect, **styled(text, body=body), **kwargs)
    try:
        return await message.edit_text(text, **styled(text, body=body), **kwargs)
    except BadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise
