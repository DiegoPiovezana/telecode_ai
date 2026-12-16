"""Rich Messages do Telegram. Só o bot gera tags, atributos e botões."""
from dataclasses import dataclass
from html import escape

from telegram import Bot, Message, MessageEntity
from telegram.error import BadRequest, EndPointNotFound


@dataclass(frozen=True)
class Block:
    tokens: list
    html: str
    group: str = ""
    header: str = ""


def literal(value):
    return escape(value, quote=False).replace("\n", "<br>")


def inline(tokens):
    tags = {MessageEntity.BOLD: "b", MessageEntity.CODE: "code", MessageEntity.PRE: "pre"}
    parts = []
    for value, kind in tokens:
        if not value:
            continue
        tag = tags.get(kind)
        text = escape(value, quote=False) if tag == "pre" else literal(value)
        parts.append(f"<{tag}>{text}</{tag}>" if tag else text)
    return "".join(parts)


def rich_body(parts):
    """Reabrir a tabela com os cabeçalhos ao mudar de página."""
    if not any(isinstance(p, Block) for p in parts):
        return ""
    html, group, header = [], "", ""
    for part in parts:
        block = isinstance(part, Block)
        current = part.group if block else ""
        if group and (group != current or (current == "table" and part.header and part.header != header)):
            html.append(f"</{group}>")
            group = ""
        if current and not group:
            group, header = current, part.header
            html.append(("<table bordered striped compact>" if group == "table" else f"<{group}>") + header)
        html.append(part.html if block else inline([part]))
    if group:
        html.append(f"</{group}>")
    return "".join(html)


def limits_html(text):
    """Deixar saldos e alertas visíveis e recolher o detalhamento do ritmo."""
    html = []
    for i, section in enumerate(text.split("\n\n━━━━━━━━━━━━━━\n\n")):
        if i:
            html.append("<hr/>")
        lines = section.splitlines()
        if not lines:
            continue
        html.append(f"<h3>{literal(lines[0])}</h3>")
        details = False
        for line in lines[1:]:
            if not line:
                continue
            safe = literal(line)
            if line in ("🎯 Meta de consumo semanal", "🎯 Sem tempo útil até o prazo"):
                html.append("<details><summary>🎯 Metas e previsão de consumo</summary>")
                details = True
                if line == "🎯 Meta de consumo semanal":
                    continue
            if details and line.startswith(("⚠", "🧠")):
                html.append("</details>")
                details = False
            if details and line.startswith(("Meta · ", "Real · ")):
                label, _, values = safe.partition(" · ")
                html.append(f"<b>{label}</b> · {values}<br>")
            elif line.startswith(("🟢", "🟠", "🔴", "⚪", "🎯", "📈", "🗓", "⏳", "📆", "🎟", "⚠", "🔄")):
                html.append(f"<h4>{safe}</h4>")
            elif line.startswith(("Sessão de limites", "Servidor de conversas", "🕒", "Amostra ·")):
                html.append(f"<i>{safe}</i><br>")
            elif line.startswith(("▰", "▱")):
                html.append(f"<code>{safe}</code><br>")
            else:
                html.append(safe + "<br>")
        if details:
            html.append("</details>")
    return "".join(html)


def content(text, body=None, *, limits=False):
    if body and body.html:
        before, _, after = text.rpartition(body.text)
        return (limits_html(before) if limits else literal(before)) + body.html + literal(after)
    if limits and not body:
        return limits_html(text)
    return ""


def payload(html):
    return {"html": html, "skip_entity_detection": True}


async def send_rich(bot, html, **options):
    if not html or not isinstance(bot, Bot):
        return None
    try:
        return await bot.do_api_request("send_rich_message", {**options, "rich_message": payload(html)},
                                        return_type=Message)
    except (BadRequest, EndPointNotFound) as error:
        if isinstance(error, BadRequest) and not _format_error(error):
            raise
        return None


def _format_error(error):
    # Sem reenvio por timeout, erro de destino, permissão, flood ou entrega incerta.
    reason = str(error).lower()
    return any(word in reason for word in ("rich_message", "rich message", "rich text", "rich_text",
                                           "can't parse", "unsupported tag", "message is too long",
                                           "message_too_long", "message text is empty", "text must be non-empty"))


async def edit_rich(message, html, keyboard=None):
    if not html or not isinstance(message, Message):
        return None
    try:
        # O PTB 22.8 omite text=None e encaminha o campo novo via api_kwargs.
        return await message.get_bot().edit_message_text(
            text=None, chat_id=message.chat_id, message_id=message.message_id, reply_markup=keyboard,
            api_kwargs={"rich_message": payload(html)})
    except BadRequest as error:
        if not _format_error(error):
            raise
        return None


async def reply_rich(message, html, protect, keyboard=None):
    if not html or not isinstance(message, Message):
        return None
    return await send_rich(message.get_bot(), html, chat_id=message.chat_id,
                           message_thread_id=message.message_thread_id, protect_content=protect, reply_markup=keyboard)
