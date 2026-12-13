"""Consulta limites de uso e histórico local do Codex para o Telegram.
"""

import os
import time
import sqlite3
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
from config import Config
from core.account_manager import AccountManager

logger = logging.getLogger(__name__)

class UsageTracker:
    def __init__(self, app_server_client=None, account_manager: Optional[AccountManager] = None):
        self.client = app_server_client
        self.account_manager = account_manager or AccountManager()
        self.db_path = Config.CODEX_HOME / "thread_history_1.sqlite"

    def get_local_stats(self) -> Dict[str, Any]:
        """Consulta estatísticas de turnos e conversas no SQLite local."""
        stats = {
            "total_turns": 0,
            "unique_threads": 0,
            "turns_today": 0,
            "turns_24h": 0,
            "completed_turns": 0,
            "failed_turns": 0
        }
        if not self.db_path.is_file():
            return stats

        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            cur = conn.cursor()
            
            cur.execute("SELECT COUNT(*) FROM thread_turns;")
            stats["total_turns"] = cur.fetchone()[0] or 0

            cur.execute("SELECT COUNT(DISTINCT thread_id) FROM thread_turns;")
            stats["unique_threads"] = cur.fetchone()[0] or 0

            now = int(time.time())
            day_ago = now - 86400
            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE started_at >= ?;", (day_ago,))
            stats["turns_24h"] = cur.fetchone()[0] or 0

            # Meia-noite no fuso horário configurado na máquina.
            today_start = int(datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE started_at >= ?;", (today_start,))
            stats["turns_today"] = cur.fetchone()[0] or 0

            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE status = 'completed';")
            stats["completed_turns"] = cur.fetchone()[0] or 0

            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE status = 'failed';")
            stats["failed_turns"] = cur.fetchone()[0] or 0

            conn.close()
        except Exception as e:
            logger.warning(f"Falha ao consultar estatísticas locais: {e}")

        return stats

    def get_remote_rate_limits(self) -> Optional[Dict[str, Any]]:
        """Consulta limites de uso no servidor."""
        if not self.client:
            return None
        try:
            return self.client.read_rate_limits()
        except Exception as e:
            logger.debug(f"Não foi possível consultar limites de uso: {e}")
            return None

    def get_remote_token_usage(self) -> Optional[Dict[str, Any]]:
        """Consulta consumo de tokens no servidor."""
        if not self.client:
            return None
        try:
            return self.client.read_token_usage()
        except Exception as e:
            logger.debug(f"Não foi possível consultar consumo de tokens: {e}")
            return None

    @staticmethod
    def brief_usage(data, now=None) -> str:
        """Usa a janela real de 300 minutos, sem confundir com a cota semanal."""
        if not isinstance(data, dict):
            return "⏱ 5h: indisponível"
        snapshot = data.get("rateLimits") or {}
        buckets = data.get("rateLimitsByLimitId") or {}
        candidates = [snapshot, buckets.get("codex", {})] + list(buckets.values())
        window = next((bucket[key] for bucket in candidates if isinstance(bucket, dict)
                       for key in ("primary", "secondary")
                       if isinstance(bucket.get(key), dict) and bucket[key].get("windowDurationMins") == 300
                       and isinstance(bucket[key].get("usedPercent"), (int, float))
                       and not isinstance(bucket[key].get("usedPercent"), bool)
                       and math.isfinite(bucket[key]["usedPercent"])), None)
        if not window:
            return "⏱ 5h: indisponível"
        used = max(0.0, min(100.0, float(window["usedPercent"])))
        text = f"⏱ 5h: {used:g}% usado"
        reset = window.get("resetsAt")
        if isinstance(reset, (int, float)) and not isinstance(reset, bool) and math.isfinite(reset):
            mins = max(0, math.ceil((reset - (time.time() if now is None else now)) / 60))
            if mins:
                duration = f"{mins // 60}h{mins % 60:02d}" if mins >= 60 else f"{mins}min"
                text += f" · renova em {duration}"
            else:
                text += " · aguardando renovação"
        return text

    def format_brief_usage(self) -> str:
        return self.brief_usage(self.get_remote_rate_limits())

    @staticmethod
    def _render_bar(used: float, total: float, width: int = 10) -> str:
        """Gera uma barra de progresso em texto: [██████░░░░]"""
        if total <= 0:
            return "indisponível"
        fraction = max(0.0, min(1.0, used / total))
        filled = int(round(fraction * width))
        empty = width - filled
        return f"[{'█' * filled}{'░' * empty}] {int(fraction * 100)}%"

    @staticmethod
    def _format_window(title: str, window: Dict[str, Any]) -> list:
        percent = window.get("usedPercent")
        if not isinstance(percent, (int, float)) or isinstance(percent, bool):
            return [f"\n{title}: indisponível"]
        used = max(0.0, min(100.0, float(percent)))
        remaining = 100.0 - used
        duration = window.get("windowDurationMins")
        duration_text = ""
        if isinstance(duration, (int, float)) and duration > 0:
            duration_text = f" ({duration / 1440:g} dias)" if duration >= 1440 and duration % 1440 == 0 else f" ({duration / 60:g} horas)" if duration >= 60 and duration % 60 == 0 else f" ({duration:g} min)"
        lines = [f"\n{title}{duration_text}",
                 f"{UsageTracker._render_bar(used, 100)} usado · {remaining:g}% restante"]
        reset = window.get("resetsAt")
        if isinstance(reset, (int, float)) and not isinstance(reset, bool):
            try:
                when = datetime.fromtimestamp(reset).astimezone()
                lines.append(f"Renova em: {when.strftime('%d/%m/%Y %H:%M')} ({when.tzname() or 'horário local'})")
            except (ValueError, OverflowError, OSError):
                pass
        return lines

    def format_usage_report(self) -> str:
        """Consulta limites remotos e histórico local sem alterar dados."""
        active_acc = self.account_manager.get_active_account()
        email = active_acc.get("email", "Não disponível") if active_acc else "Não disponível"
        lines = ["📊 Uso do Codex", f"👤 Conta: {email}"]
        data = self.get_remote_rate_limits()
        if isinstance(data, dict):
            snapshot = data.get("rateLimits") or {}
            plan = snapshot.get("planType")
            if plan:
                lines.append(f"💳 Plano: {str(plan).upper()}")
            buckets = data.get("rateLimitsByLimitId") or {}
            if not buckets and snapshot:
                buckets = {snapshot.get("limitId") or "codex": snapshot}
            shown = False
            for bucket_id, bucket in buckets.items():
                if not isinstance(bucket, dict):
                    continue
                label = bucket.get("limitName") or bucket_id
                if len(buckets) > 1:
                    lines.append(f"\n📦 Limite: {label}")
                for title, key in (("⏱️ Janela principal", "primary"), ("📅 Janela secundária", "secondary")):
                    window = bucket.get(key)
                    if isinstance(window, dict):
                        lines.extend(self._format_window(title, window))
                        shown = True
            if not shown:
                lines.append("\nLimites de uso indisponíveis nesta consulta.")
            credits = snapshot.get("credits")
            if isinstance(credits, dict):
                if credits.get("unlimited") is True:
                    lines.append("\n🪙 Créditos: ilimitados")
                elif credits.get("balance") is not None:
                    lines.append(f"\n🪙 Saldo de créditos: {credits['balance']}")
            reset_credits = data.get("rateLimitResetCredits")
            if isinstance(reset_credits, dict) and reset_credits.get("availableCount") is not None:
                lines.append(f"🔄 Créditos de renovação: {reset_credits['availableCount']}")
            if data.get("ordinaryUsageAllowed") is False:
                lines.append("⚠️ A conta informa que o uso incluído está indisponível no momento.")
        else:
            lines.append("\n⚠️ Não foi possível consultar os limites agora. Tente novamente.")

        local = self.get_local_stats()
        lines.extend(["\n📈 Atividade no ambiente do bot (todas as contas)",
                      f"• Hoje: {local['turns_today']} turnos",
                      f"• Últimas 24h: {local['turns_24h']} turnos",
                      f"• Histórico: {local['total_turns']} turnos em {local['unique_threads']} conversas"])
        return "\n".join(lines)
