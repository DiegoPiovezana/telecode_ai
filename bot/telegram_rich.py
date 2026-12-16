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
            html.append(("<table bordered striped>" if group == "table" else f"<{group}>") + header)
        html.append(part.html if block else inline([part]))
    if group:
        html.append(f"</{group}>")
    return "".join(html)


DIVIDER = "━━━━━━━━━━━━━━"


def _field(line):
    """Somente rótulos do bot recebem destaque. Todo valor permanece literal."""
    safe = literal(line)
    if line.startswith("📊 Saldo médio · "):
        return "<b>📊 Saldo médio</b><br>" + "<br>".join(safe.split(" · ")[1:])
    if line.startswith("Leituras · "):
        return safe.replace("  ·  ", "<br>")
    if line.startswith(("📁 ", "🕒 ", "📧 ", "Página ", "Parte ", "Amostra ·", "Ritmo inicial",
                        "Ritmo observado", "Sessão de limites", "Servidor de conversas")):
        return f"<i>{safe}</i>"
    if line.startswith(("▰", "▱")):
        return f"<code>{safe}</code>"
    if line.startswith(("⚠", "🔒", "🔴", "🟠", "⚪", "🟢", "✅", "🔔", "🔕", "❌", "⏹", "🔐", "❓", "👁", "🙈")):
        return f"<b>{safe}</b>"
    label, sep, value = safe.partition(" · ")
    if sep and len(label) <= 32:
        return f"<b>{label}</b> · {value}"
    if line.startswith(("👤 ", "💬 ", "🔹 ", "🎯 ", "📊 ", "📈 ", "🧠 ", "📋 ", "🗓 ", "🗂 ")):
        return f"<b>{safe}</b>"
    return safe


def _paragraph(lines):
    return "<p>" + "<br>".join(_field(line) for line in lines) + "</p>"


def panel_html(text):
    """Preservar os parágrafos e separar controles, avisos e grupos de campos."""
    title, _, rest = text.partition("\n")
    if not rest.strip():
        return ""
    html = [f"<h3>{literal(title)}</h3>"]
    for part in rest.lstrip("\n").split("\n\n"):
        lines = part.strip().splitlines()
        if not lines:
            continue
        if lines == [DIVIDER]:
            html.append("<hr/>")
            continue
        if lines[0] == "📝 Prévia da resposta" and len(lines) > 1:
            html.append("<blockquote><b>📝 Prévia da resposta</b><br>" + literal("\n".join(lines[1:])) + "</blockquote>")
        elif lines[0].startswith(("⚠", "🚫")):
            html.append("<blockquote>" + "<br>".join(_field(line) for line in lines) + "</blockquote>")
        else:
            html.append(_paragraph(lines))
    return "<br>".join(html)


def accounts_html(text):
    """Cartões por conta. Não buscar e-mails ou alterar a seleção ao formatar."""
    overview, *cards = text.split("\n\n" + DIVIDER + "\n\n")
    html = [panel_html(overview)]
    for card in cards:
        name, _, rest = card.strip().partition("\n")
        html.append("<hr/>")
        if not name.startswith(("✅ ", "🔹 ")):
            if name:
                html.append(_paragraph(card.strip().splitlines()))
            continue
        html.append(f"<h4>{literal(name)}</h4>")
        fields, windows, notes = [], [], []
        for line in rest.splitlines():
            if line.startswith(("5h · ", "Semanal · ")):
                label, value = line.split(" · ", 1)
                amount, _, reset = value.partition(" · ")
                if amount.startswith("renova"):
                    amount, reset = "", amount
                windows.append((label, amount, reset))
            elif line.startswith(("📧 ", "Conversas e limites", "Só limites")):
                fields.append(line)
            elif line.startswith(("🔴 ", "🟠 ")):
                status, _, renewal = line.partition(" · ")
                notes.append(status)
                if renewal:
                    notes.append(renewal.capitalize())
            elif line.startswith("🎟"):
                count, _, expiry = line.rpartition(" · ")
                if expiry.startswith(("expira ", "primeiro expira ")):
                    notes.extend([count, expiry.capitalize()])
                else:
                    notes.append(line)
            elif line:
                notes.append(line)
        if fields:
            html.append(_paragraph(fields))
        if notes:
            html.append(_paragraph(notes[:1]))
            if len(notes) > 1:
                html.append(_paragraph(notes[1:]))
        if windows:
            rows = []
            for label, amount, reset in windows:
                value = f"<b>{literal(amount)}</b>" if amount else ""
                if reset:
                    value += ("<br>" if value else "") + literal(reset)
                rows.append(f"<tr><th>{literal(label)}</th><td>{value}</td></tr>")
            html.append("<table bordered striped>" + "".join(rows) + "</table>")
    return "<br>".join(html)


def limits_html(text):
    """Manter saldos e alertas visíveis, com um intervalo entre seções."""
    html = []
    for section in text.split("\n\n" + DIVIDER + "\n\n"):
        title, _, rest = section.partition("\n")
        if html:
            html.append("<hr/>")
        html.append(f"<h3>{literal(title)}</h3>")
        details = False
        lines = []

        def flush():
            if lines:
                html.append(_paragraph(lines))
                lines.clear()

        for line in rest.splitlines():
            if not line:
                flush()
                continue
            if line in ("🎯 Meta de consumo semanal", "🎯 Sem tempo útil até o prazo"):
                flush()
                html.append("<details><summary>🎯 Metas e previsão de consumo</summary>")
                details = True
                if line == "🎯 Meta de consumo semanal":
                    continue
            if details and line.startswith(("⚠", "🧠", "📊 Saldo geral", "📨 ")):
                flush()
                html.append("</details>")
                details = False
            if line.startswith(("🟢", "🟠", "🔴", "⚪", "🎯", "📈", "🗓", "⏳", "📆", "🎟", "⚠", "🔄", "📊", "🧠")):
                flush()
                html.append(f"<h4>{literal(line)}</h4>")
            else:
                if line.startswith(("Meta · ", "Real · ", "Saldo zera ", "Ritmo inicial", "Ritmo observado",
                                    "Próxima renovação", "Autorizadas no projeto ·", "Todas ·")):
                    flush()
                lines.append(line)
        flush()
        if details:
            html.append("</details>")
    return "<br>".join(html)


def content(text, body=None, *, limits=False):
    if body:
        before, _, after = text.rpartition(body.text) if body.text else (text, "", "")
        if not body.html and not before.strip():
            return ""
        intro = before.strip()
        header = (limits_html(intro) if limits else panel_html(intro)) if intro else ""
        message = body.html
        if not message:
            # As marcas usam offsets UTF-16. Nunca interpretar a fala original como HTML.
            raw = body.text.encode("utf-16-le")
            tokens, pos = [], 0
            for style, start, end in body.spans:
                tokens.append((raw[pos:start*2].decode("utf-16-le"), None))
                tokens.append((raw[start*2:end*2].decode("utf-16-le"), style))
                pos = end*2
            tokens.append((raw[pos:].decode("utf-16-le"), None))
            message = inline(tokens)
        return ((header or literal(intro)) + "<br><hr/><br>" if intro else "") + message + literal(after)
    if limits:
        return limits_html(text)
    if text.startswith(("👤 Minhas contas\n", "👤 Contas autorizadas · ")):
        return accounts_html(text)
    return panel_html(text)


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
    return await edit_rich_at(message.get_bot(), message.chat_id, message.message_id, html, keyboard)


async def edit_rich_at(bot, chat_id, message_id, html, keyboard=None):
    if not html or not isinstance(bot, Bot):
        return None
    try:
        # O PTB 22.8 omite text=None e encaminha o campo novo via api_kwargs.
        return await bot.edit_message_text(
            text=None, chat_id=chat_id, message_id=message_id, reply_markup=keyboard,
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
