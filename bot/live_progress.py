"""Editar somente a confirmação daquele envio. Nenhuma publicação em outro destino."""
import asyncio
import time

from telegram import MessageEntity
from telegram.error import BadRequest, RetryAfter

from bot.desktop_ui import Body, _units, styled
from bot.telegram_rich import content, edit_rich, edit_rich_at, literal
from core import security
from core.prompt_usage import title
from core.telegram_settings import copy_allowed, preferences

INTERVAL = 3


def frame(meter, summaries):
    live = meter.progress
    seconds = int(time.monotonic() - meter.started)
    # Após meio minuto, um relógio parado em uma etapa só exige quatro edições por minuto.
    if seconds >= 30:
        seconds -= seconds % 15
    mins, sec = divmod(seconds, 60)
    activity = next(reversed(live.active.values()))[1] if live.active else "Processando o pedido"
    tokens = "Aguardando medição de tokens"
    if meter.previous:
        tokens = f"{meter.total[0]:,} tokens".replace(",", ".") + (" · parcial" if meter.partial else "")
    lines = [f"🧠 Codex trabalhando · {mins:02}:{sec:02}", title(meter.pair), "",
             "🔧 " + activity]
    if live.recent:
        lines.append("Etapas anteriores · " + " → ".join(live.recent))
    lines.extend(["", "⚡ " + tokens])
    if meter.total[0] >= 1_000_000:
        lines.append("⚠️ Consumo alto · inclui cache")
    text = "\n".join(lines)
    if not summaries or not live.summary:
        return text, None
    label = "💭 Resumo do Codex"
    quote = live.summary
    prefix = label + "\n"
    spans = ((MessageEntity.BOLD, 0, _units(label)),
             (MessageEntity.EXPANDABLE_BLOCKQUOTE, _units(prefix), _units(prefix + quote)),
             (MessageEntity.ITALIC, _units(prefix), _units(prefix + quote)))
    html = f"<details><summary>{label}</summary><p><i>{literal(quote)}</i></p></details>"
    body = Body(prefix + quote, spans, html)
    return text + "\n\n" + body.text, body


async def refresh(service, owner, route, view, meter, message, topic, protected, previous):
    """Revalidar também entre Rich Text e entidades, sem criar outra mensagem."""
    for rich in (True, False):
        if topic:
            await topic.guard()
        security.policy.require()
        service._check(owner, route)
        settings = preferences(service.gate, owner, route.scope)
        if (meter.finished or not meter.progress or not settings.get("monitor", True)
                or service._executor.meter is not meter or view.thread_id != meter.tid
                or view.stamp != (route.tag, service.session)):
            return None
        if topic:
            if topic.tid != meter.tid or (topic.forum.protect(owner) and not protected):
                return None
        elif message.chat_id != owner or (not copy_allowed(service.gate, owner) and not message.has_protected_content):
            return None
        text, body = frame(meter, not security.policy.level and settings.get("live_summaries", True))
        if text == previous:
            return previous
        if rich:
            html = content(text, body)
            changed = (await edit_rich_at(topic.bot, topic.chat, message, html) if topic
                       else await edit_rich(message, html))
            if not changed:
                continue
        elif topic:
            await topic.bot.edit_message_text(chat_id=topic.chat, message_id=message, text=text,
                                              **styled(text, body=body))
        else:
            await message.edit_text(text, **styled(text, body=body))
        return text


async def follow(service, client, worker, owner, route, view, message, *, topic=None, protected=False):
    if not worker:
        return
    previous, delay = "", INTERVAL
    while True:
        if (await asyncio.wait([worker], timeout=delay))[0]:
            return
        delay = INTERVAL
        meter = service._executor.meter
        if not meter or meter.client != client or not meter.live or not meter.progress:
            break
        try:
            # Não consultar participantes do grupo se nem o relógio visível mudou.
            if previous and not meter.progress.summary and frame(meter, False)[0] == previous:
                continue
            async with asyncio.timeout(15):
                previous = await refresh(service, owner, route, view, meter, message, topic, protected, previous)
            if previous is None:
                break
        except RetryAfter as exc:
            retry = exc.retry_after
            delay = max(INTERVAL, retry.total_seconds() if hasattr(retry, "total_seconds") else retry)
        except BadRequest as exc:
            if "message is not modified" not in str(exc).lower():
                break
        except Exception:
            # Falha de visualização não interrompe o turno nem repete o envio.
            break
    if not worker.done():
        await asyncio.wait([worker])
