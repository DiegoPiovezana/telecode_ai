"""Usage and Quota Tracker for Codex CLI.

Aggregates:
- Rate limits and quotas from Codex App-Server (account/rateLimits/read)
- Token usage summaries (account/usage/read)
- Turn & thread statistics from local SQLite database (thread_history_1.sqlite)
- Formatted Markdown progress bars and summaries for Telegram.
"""

import os
import time
import sqlite3
import logging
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
        """Query local SQLite database for turns and sessions stats."""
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

            # Start of today (UTC)
            today_start = now - (now % 86400)
            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE started_at >= ?;", (today_start,))
            stats["turns_today"] = cur.fetchone()[0] or 0

            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE status = 'completed';")
            stats["completed_turns"] = cur.fetchone()[0] or 0

            cur.execute("SELECT COUNT(*) FROM thread_turns WHERE status = 'failed';")
            stats["failed_turns"] = cur.fetchone()[0] or 0

            conn.close()
        except Exception as e:
            logger.warning(f"Failed to query local SQLite stats: {e}")

        return stats

    def get_remote_rate_limits(self) -> Optional[Dict[str, Any]]:
        """Fetch rate limits snapshot from app server."""
        if not self.client:
            return None
        try:
            return self.client.read_rate_limits()
        except Exception as e:
            logger.debug(f"Could not read remote rate limits: {e}")
            return None

    def get_remote_token_usage(self) -> Optional[Dict[str, Any]]:
        """Fetch token usage snapshot from app server."""
        if not self.client:
            return None
        try:
            return self.client.read_token_usage()
        except Exception as e:
            logger.debug(f"Could not read remote token usage: {e}")
            return None

    @staticmethod
    def _render_bar(used: float, total: float, width: int = 10) -> str:
        """Render a text progress bar: [██████░░░░]"""
        if total <= 0:
            return "N/A"
        fraction = max(0.0, min(1.0, used / total))
        filled = int(round(fraction * width))
        empty = width - filled
        return f"[{'█' * filled}{'░' * empty}] {int(fraction * 100)}%"

    def format_usage_report(self) -> str:
        """Generate a complete Markdown report for Telegram."""
        active_acc = self.account_manager.get_active_account()
        email = active_acc.get("email", "Not Logged In") if active_acc else "Not Logged In"
        name = active_acc.get("name", "Unknown") if active_acc else "Unknown"

        lines = [
            "📊 **Codex Usage & Account Quota**",
            "━━━━━━━━━━━━━━━━━━━━━━",
            f"👤 **Account**: `{email}`",
            f"🏷️ **User**: {name}",
        ]

        # Rate limits snapshot
        rate_limits = self.get_remote_rate_limits()
        if rate_limits and isinstance(rate_limits, dict):
            snapshot = rate_limits.get("rateLimits", {}) or {}
            plan_type = snapshot.get("planType") or "Standard"
            lines.append(f"💳 **Plan**: `{plan_type.upper()}`")
            
            # Primary limit window
            primary = snapshot.get("primary")
            if primary and isinstance(primary, dict):
                used = primary.get("usedRequests", 0)
                limit = primary.get("maxRequests", 0)
                reset_at = primary.get("resetAt")
                
                bar = self._render_bar(used, limit)
                lines.append("\n⏱️ **Primary Request Window:**")
                lines.append(f"  {bar}")
                lines.append(f"  • Used: `{used}/{limit}` requests")
                if reset_at:
                    lines.append(f"  • Resets at: `{reset_at}`")

            # Secondary window
            secondary = snapshot.get("secondary")
            if secondary and isinstance(secondary, dict):
                used_s = secondary.get("usedRequests", 0)
                limit_s = secondary.get("maxRequests", 0)
                bar_s = self._render_bar(used_s, limit_s)
                lines.append("\n📅 **Secondary Window:**")
                lines.append(f"  {bar_s} (`{used_s}/{limit_s}`)")

            credits = snapshot.get("credits")
            if credits and isinstance(credits, dict):
                avail = credits.get("available", 0)
                lines.append(f"\n🪙 **Reset Credits**: `{avail}`")

        # Local SQLite statistics
        local = self.get_local_stats()
        lines.extend([
            "\n📈 **Local Activity & History:**",
            f"  • Turns today: `{local['turns_today']}`",
            f"  • Turns past 24h: `{local['turns_24h']}`",
            f"  • Total recorded turns: `{local['total_turns']}`",
            f"  • Total chat threads: `{local['unique_threads']}`",
        ])

        if local["total_turns"] > 0:
            success_rate = (local["completed_turns"] / local["total_turns"]) * 100
            lines.append(f"  • Success rate: `{success_rate:.1f}%`")

        lines.extend([
            "━━━━━━━━━━━━━━━━━━━━━━",
            "💡 _Tip: Switch accounts anytime with /accounts or /switch to bypass rate limits!_"
        ])

        return "\n".join(lines)
