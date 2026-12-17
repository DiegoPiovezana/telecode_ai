"""Catálogo oficial de ícones do Telegram e preferências do fórum pessoal."""

import asyncio
import logging
import time

from telegram.error import RetryAfter

logger = logging.getLogger(__name__)
MODES = {"icon": "Ícone oficial", "title": "Emoji no título", "off": "Desativado"}
# Alternativas semânticas distintas. O catálogo do Telegram varia ao longo do tempo.
SYMBOLS = {
    "🟢": ("Disponível", ("💬", "🆒")),
    "⚙️": ("Executando", ("⚡", "🤖")),
    "🟡": ("Pergunta", ("❓", "⁉")),
    "🟠": ("Aprovação", ("✍", "👀")),
    "🔒": ("Em uso no PC", ("💻", "🖥")),
    "🔴": ("Limite ou falha", ("❗", "‼")),
    "✅": ("Concluída", ("✅", "🏁")),
    "⚪": ("A verificar", ("🔎", "🔍")),
}


def mode(group):
    # A preferência anterior era booleana. Respeitar quem já desativou.
    if not group.get("indicators", True):
        return "off"
    return group.get("indicator_mode", "icon")


def original(event):
    # Ausência de emoji no resultado da criação significa o balão padrão.
    # Na edição, ausência significa que o ícone não mudou (tratada pelo chamador).
    return getattr(event, "icon_custom_emoji_id", None) or ""


class Catalog:
    def __init__(self):
        self.until = 0
        self.allowed = set()
        self.selected = {}
        self.lock = asyncio.Lock()

    def load(self, stickers):
        choices = {}
        allowed = set()
        for sticker in stickers:
            identifier = sticker.custom_emoji_id
            if not identifier or not identifier.isascii() or not identifier.isdigit():
                continue
            allowed.add(identifier)
            emoji = (sticker.emoji or "").replace("\ufe0f", "")
            for key, (_, options) in SYMBOLS.items():
                if emoji in options:
                    rank = (not (sticker.is_animated or sticker.is_video), options.index(emoji), identifier)
                    if key not in choices or rank < choices[key][0]:
                        choices[key] = rank, emoji, identifier
        self.allowed = allowed
        self.selected = {key: (emoji, identifier) for key, (_, emoji, identifier) in choices.items()}

    async def refresh(self, bot):
        async with self.lock:
            if time.monotonic() < self.until:
                return
            try:
                async with asyncio.timeout(6):
                    self.load(await bot.get_forum_topic_icon_stickers())
                ttl = 86400 if self.selected else 300
            except RetryAfter as exc:
                self.load(())
                delay = exc.retry_after
                self.until = time.monotonic() + max(30, delay.total_seconds()
                                                    if hasattr(delay, "total_seconds") else delay)
                raise
            except Exception as exc:
                self.load(())
                logger.warning("Catálogo de ícones indisponível (%s)", type(exc).__name__)
                ttl = 300
            self.until = time.monotonic() + ttl

    def restorable(self, row):
        value = row.get("original_icon")
        return value == "" or value in self.allowed

    def target(self, row, style, symbol):
        """None omite o campo. Uma string vazia devolve o balão colorido original."""
        if style == "icon" and symbol:
            if not self.restorable(row) or symbol not in self.selected:
                return None
            desired = self.selected[symbol][1]
        elif "applied_icon" in row or row.get("icon_uncertain"):
            desired = row.get("original_icon")
        else:
            return None
        if not row.get("icon_uncertain") and desired == row.get("applied_icon", row.get("original_icon")):
            return None
        return desired


async def settings(forum, update, context, group, notice):
    from bot.desktop_panels import panel
    from core.telegram_settings import preferences
    style = mode(group)
    restoring = preferences(forum.gate, update.effective_user.id, forum.scope).get("auto_restore", True)
    catalog = forum.indicators.catalog
    if style == "icon" and restoring:
        try:
            await catalog.refresh(forum.bot)
        except RetryAfter as exc:
            forum.indicators.defer(exc)
    lines = ["🎨 Status dos tópicos", "", "🗂 " + (forum.group_name or "Grupo privado")[:70],
             "Modo atual · " + MODES[style]]
    if notice:
        lines += ["", notice]
    if style != "off" and not restoring:
        lines += ["", "⏸ Indicadores pausados. Ative a retomada automática em Permissões "
                  "para que o bot possa guardar os originais."]
    elif style == "icon":
        if not catalog.selected:
            lines += ["", "⚪ Catálogo indisponível. O bot tentará novamente."]
        else:
            lines += [""] + [f"{catalog.selected[key][0]}  {label}" for key, (label, _) in SYMBOLS.items()
                             if key in catalog.selected]
            protected = sum(not catalog.restorable(row) for row in group["topics"].values())
            if protected:
                lines += ["", f"🛡 Ícones preservados · {protected}",
                          "Se o tópico usa o balão padrão, confirme em Gerenciar vínculos → Registrar balão padrão.",
                          "", "Se usa um emoji, edite o ícone no Telegram com o bot ligado. "
                          "Ícones fora do catálogo ficam protegidos."]
    elif style == "title":
        lines += [""] + [f"{key}  {label}" for key, (label, _) in SYMBOLS.items()]
    else:
        lines += ["", "Os tópicos mantêm seus títulos e ícones originais."]
    lines += ["", "A troca é gradual. O Telegram pode mostrar avisos de edição."]
    key = group["key"]
    buttons = [(label, ("topics_indicators", key, group.get("indicator_revision"), choice))
               for choice, label in MODES.items() if choice != style]
    buttons.append(("↩️ Administração", ("topics_admin", key)))
    return await panel(update, context, "\n".join(lines), buttons)
