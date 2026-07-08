from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable


@dataclass
class Alert:
    reason: str
    summary: str
    details: dict = field(default_factory=dict)
    ts: float = field(default_factory=time.time)


class Rule:
    reason: str

    def evaluate(self, log_tail: str, now: float) -> Alert | None:
        raise NotImplementedError


class Watchdog:
    """Cron-driven health watchdog with per-reason cooldown.

    Not a daemon. Run it as its own cron entry every 5-15 minutes.
    """

    def __init__(
        self,
        state_db: Path,
        log_path: Path | None,
        notifier: Callable[[Alert], None],
        *,
        tail_bytes: int = 200_000,
        default_cooldown_seconds: int = 6 * 3600,
        clock: Callable[[], float] = time.time,
    ):
        self.state_db = Path(state_db)
        self.log_path = Path(log_path) if log_path else None
        self.notifier = notifier
        self.tail_bytes = tail_bytes
        self.default_cooldown_seconds = default_cooldown_seconds
        self.clock = clock
        self._rules: list[Rule] = []
        self._cooldowns: dict[str, int] = {}
        self._ensure_schema()

    def add_rule(self, rule: Rule, cooldown_seconds: int | None = None) -> None:
        self._rules.append(rule)
        if cooldown_seconds is not None:
            self._cooldowns[rule.reason] = cooldown_seconds

    def check(self) -> list[Alert]:
        now = self.clock()
        tail = self._read_tail() if self.log_path else ""
        emitted: list[Alert] = []
        seen_reasons: set[str] = set()

        for rule in self._rules:
            if rule.reason in seen_reasons:
                continue
            alert = rule.evaluate(tail, now)
            if alert is None:
                continue
            seen_reasons.add(alert.reason)
            if not self._is_in_cooldown(alert.reason, now):
                self._record(alert.reason, now)
                self.notifier(alert)
                emitted.append(alert)
        return emitted

    def _read_tail(self) -> str:
        if self.log_path is None or not self.log_path.exists():
            return ""
        size = self.log_path.stat().st_size
        with self.log_path.open("rb") as f:
            if size > self.tail_bytes:
                f.seek(size - self.tail_bytes)
            data = f.read()
        return data.decode("utf-8", errors="replace")

    def _cooldown_for(self, reason: str) -> int:
        return self._cooldowns.get(reason, self.default_cooldown_seconds)

    def _is_in_cooldown(self, reason: str, now: float) -> bool:
        with self._conn() as c:
            row = c.execute(
                "SELECT last_ts FROM cooldown WHERE reason = ?", (reason,)
            ).fetchone()
        if row is None:
            return False
        return (now - row[0]) < self._cooldown_for(reason)

    def _record(self, reason: str, now: float) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO cooldown(reason, last_ts) VALUES(?, ?) "
                "ON CONFLICT(reason) DO UPDATE SET last_ts = excluded.last_ts",
                (reason, now),
            )

    def _ensure_schema(self) -> None:
        self.state_db.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS cooldown ("
                " reason TEXT PRIMARY KEY,"
                " last_ts REAL NOT NULL"
                ")"
            )

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.state_db)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()
