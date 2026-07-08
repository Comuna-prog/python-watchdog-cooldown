from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from watchdog_cooldown import Alert, PatternRule, StaleMarkerRule, Watchdog


class Clock:
    def __init__(self, start: float = 1_000_000.0):
        self.now = start

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def _write_log(tmp_path: Path, content: str) -> Path:
    p = tmp_path / "service.log"
    p.write_text(content, encoding="utf-8")
    return p


def _make_watchdog(tmp_path: Path, log_path: Path, clock: Clock, cooldown_seconds: int = 3600) -> tuple[Watchdog, list[Alert]]:
    received: list[Alert] = []
    wd = Watchdog(
        state_db=tmp_path / "state.sqlite",
        log_path=log_path,
        notifier=received.append,
        default_cooldown_seconds=cooldown_seconds,
        clock=clock,
    )
    return wd, received


def test_pattern_rule_fires_once_then_respects_cooldown(tmp_path):
    log = _write_log(tmp_path, "INFO starting\nERROR something broke\nINFO done\n")
    clock = Clock()
    wd, received = _make_watchdog(tmp_path, log, clock, cooldown_seconds=3600)
    wd.add_rule(PatternRule(reason="log_error", pattern=r"\bERROR\b"))

    wd.check()
    assert len(received) == 1
    assert received[0].reason == "log_error"

    # Immediate re-check within cooldown produces no new alert
    wd.check()
    assert len(received) == 1

    # After cooldown expires, alert fires again
    clock.advance(3601)
    wd.check()
    assert len(received) == 2


def test_multiple_reasons_fire_in_same_run(tmp_path):
    log = _write_log(tmp_path, "ERROR bad\nTraceback (most recent call last)\n[CRON RUN END] 2000-01-01T00:00:00\n")
    clock = Clock(start=1_700_000_000.0)  # far in the future vs the marker line
    wd, received = _make_watchdog(tmp_path, log, clock)
    wd.add_rule(PatternRule(reason="log_error", pattern=r"\bERROR\b"))
    wd.add_rule(StaleMarkerRule(reason="cron_stalled", marker=r"\[CRON RUN END\]", max_age_seconds=1800))

    wd.check()
    reasons = sorted(a.reason for a in received)
    assert reasons == ["cron_stalled", "log_error"]


def test_stale_marker_reports_fresh_marker_as_ok(tmp_path):
    from datetime import datetime, timezone

    fresh_ts = datetime.fromtimestamp(1_700_000_000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    log = _write_log(tmp_path, f"[CRON RUN END] {fresh_ts}\n")
    clock = Clock(start=1_700_000_120.0)  # 2 minutes later
    wd, received = _make_watchdog(tmp_path, log, clock)
    wd.add_rule(StaleMarkerRule(reason="cron_stalled", marker=r"\[CRON RUN END\]", max_age_seconds=1800))

    wd.check()
    assert received == []


def test_missing_log_file_still_lets_watchdog_run(tmp_path):
    clock = Clock()
    wd, received = _make_watchdog(tmp_path, tmp_path / "does_not_exist.log", clock)
    wd.add_rule(PatternRule(reason="log_error", pattern=r"ERROR"))
    wd.check()
    assert received == []
