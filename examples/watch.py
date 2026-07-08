"""Example wire-up. Copy this into your service directory and adapt.

Run as a cron entry every 15 minutes:
    */15 * * * * /usr/bin/python /opt/health/watch.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from watchdog_cooldown import Alert, PatternRule, StaleMarkerRule, Watchdog


def notify(alert: Alert) -> None:
    # Replace with your real transport (Slack, Teams, email, etc.).
    print(f"[ALERT] {alert.reason}: {alert.summary}")


def main() -> None:
    wd = Watchdog(
        state_db=Path("state.sqlite"),
        log_path=Path("service.log"),
        notifier=notify,
        tail_bytes=200_000,
        default_cooldown_seconds=6 * 3600,
    )
    wd.add_rule(PatternRule(reason="log_error", pattern=r"\bERROR\b|Traceback"))
    wd.add_rule(
        StaleMarkerRule(
            reason="cron_stalled",
            marker=r"\[CRON RUN END\]",
            max_age_seconds=45 * 60,
        )
    )
    wd.check()


if __name__ == "__main__":
    main()
