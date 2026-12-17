"""Recibo de um único tópico. Só o botão final autoriza um novo turno."""
import secrets
import time

from bot.conversation_accounts import track
from bot.desktop_ui import quick_keys
from bot.turn_report import CONTINUE, Delivery
from core.desktop_rpc import DesktopError

STALE = "O recibo ou a conversa mudou. Use /status."
STAGES = {
    "clients": "Verificação dos processos do Codex",
    "writer": "Conferência da trava e do histórico",
    "proxy": "Consulta das conversas abertas no PC",
    "identity": "Validação da conta ou do acesso",
    "events": "Leitura dos eventos do turno",
    "cancelled": "Acompanhamento cancelado ou prazo esgotado",
    "session": "Alteração de sessão durante o turno",
}


async def panel(topic, text, actions, receipt=None, proof=None, *, delivery=None):
    nonce = secrets.token_hex(12)
    start, view, interaction = time.monotonic(), topic.view, topic.interaction
    keyboard = quick_keys([[(label, nonce + ":" + key)] for key, label in actions.items()], "topic:receipt")
    mid = await topic.post(text, keyboard=keyboard)
    if interaction == topic.interaction and view is topic.view:
        topic.receipt_panel = (mid, nonce, start, view, receipt, proof, actions, delivery)


async def offer(topic, state):
    receipt = topic.service.outbox.pending(topic.tid)
    if receipt and state in ("uncertain", "unknown"):
        stage = STAGES.get(receipt.state)
        detail = ("\n\nÚltima falha registrada · " + stage) if stage else ""
        await panel(topic, "🧾 Recibo pendente\n\nVou verificar se o turno terminou e se a fila está vazia. "
                    "Nenhuma mensagem será reenviada." + detail,
                    {"review": "🔎 Verificar recibo"}, receipt)
    elif not receipt and topic.view.abort_stamp and topic.view.method == "turn/start":
        if topic.pending:
            return await topic.post("📝 Há um rascunho neste tópico. Revise ou cancele o rascunho antes de continuar.")
        await panel(topic, "⏸ Turno interrompido\n\nO pedido original continua no histórico. "
                    "Você pode conferir o texto e digitar uma correção ou preparar uma continuação.",
                    {"continue": "🔄 Continuar tarefa", "read": "📝 Revisar pedido"})


async def click(topic, context, query, mid):
    saved = topic.receipt_panel
    if not saved or saved[0] != mid:
        return await query.answer(STALE, show_alert=True)
    _, nonce, start, view, receipt, proof, actions, delivery = saved
    key = query.data.split(":")[-1]
    if (key not in actions or query.data != f"topic:receipt:{nonce}:{key}"
            or time.monotonic() - start > 120):
        return await query.answer(STALE, show_alert=True)
    topic.receipt_panel = None
    await query.answer()
    if key == "cancel":
        return await topic.post("Cancelado. Nada enviado ao Codex.")
    service = topic.service
    if service.running:
        raise DesktopError("Ainda há uma execução em andamento. Use /status.")
    await topic.guard()
    await topic.read()
    if (view != topic.view or view.preference != topic.view.preference
            or view.model_pair != topic.view.model_pair or view.desktop_access != topic.view.desktop_access
            or service.outbox.pending(topic.tid) != receipt):
        raise DesktopError(STALE)
    label = f"💬 {topic.name[:70]}\n👤 {service.route.title}"
    if time.monotonic() - start > 120:
        raise DesktopError(STALE)
    if key in ("review", "close"):
        missing = view.status == ("notLoaded", "completed") and receipt.state == "unknown"
        if missing and (await service.status(topic.owner, topic.tid, receipt.client_id))[0] != "unknown":
            raise DesktopError(STALE)
        try:
            stamp = await service.review_receipt(topic.owner, topic.view, receipt, confirm=proof)
        except DesktopError as exc:
            return await topic.post(f"🔒 Recibo preservado\n\n{exc}\n\nNenhum pedido foi repetido.")
        if key == "review" and missing:
            return await panel(topic, f"⚠️ Entrega não localizada\n{label}\n\n"
                               "A fila está vazia. Confira o histórico no PC antes de encerrar o recibo local. "
                               "O pedido pode ter sido executado. Nenhum texto será reenviado.",
                               {"close": "Conferi no PC · encerrar recibo", "cancel": "Cancelar"}, receipt, stamp)
        if key == "review":
            return await panel(topic, f"⏸ Interrupção confirmada\n{label}\n\n"
                               "Fila vazia. Pode haver trabalho parcial. "
                               "Encerrar remove apenas o recibo local. A trava do PC continua valendo para envios.",
                               {"close": "✅ Encerrar recibo", "cancel": "Cancelar"}, receipt, stamp)
        await topic.post("✅ Recibo encerrado\n\nHistórico preservado. Nada reenviado.")
        await topic.read()
        if topic.view.turn_id != view.turn_id or topic.view.status != view.status:
            return await topic.post("O último turno mudou. Confira /status antes de continuar.")
        await topic.pin(force=True)
        return await offer(topic, "none")
    if key == "read":
        return await topic.show()
    if not view.abort_stamp or view.method != "turn/start" or service.outbox.busy() or topic.pending:
        raise DesktopError(STALE)
    if key == "continue":
        from core.project_access import indicator, MODES
        from core.prompt_usage import title
        access = MODES[view.desktop_access] if service.desktop_mode else indicator(service)
        return await panel(topic, f"🔄 Confirmar continuação?\n{label}\n{access}\n"
                           f"🧠 {title(view.preference or view.model_pair)}\n\n"
                           f"Vou enviar esta instrução com o contexto original à conta indicada.\n\n{CONTINUE}",
                           {"send": "✅ Enviar continuação", "cancel": "Cancelar"},
                           delivery=Delivery(service.route.title))
    if key == "send" and delivery:
        selected = await topic.prioritize()
        if selected is not topic:
            await selected.post("⚡ A conta mudou. Nada enviado. Confira a nova conta em /status.")
            return
        if time.monotonic() - start > 120 or topic.view != view or topic.pending:
            raise DesktopError(STALE)
        await topic.progress(mid, "⏳ Verificando a conversa original. Acompanhe em /status.")
        track(context, topic.submit(view, CONTINUE, mid, context, source=None,
                                    delivery=delivery, protected=topic.forum.protect(topic.owner)))
