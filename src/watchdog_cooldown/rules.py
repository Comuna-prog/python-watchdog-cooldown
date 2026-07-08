from __future__ import annotations

import re
from dataclasses import dataclass

from .core import Alert, Rule


@dataclass
class PatternRule(Rule):
    """Fires an Alert if the log tail contains any match of a regex pattern."""

    reason: str
    pattern: str
    max_examples: int = 3

    def evaluate(self, log_tail: str, now: float) -> Alert | None:
        matches = re.findall(self.pattern, log_tail)
        if not matches:
            return None
        examples = matches[: self.max_examples]
        return Alert(
            reason=self.reason,
            summary=f"{len(matches)} matches of pattern {self.pattern!r} in log tail",
            details={"count": len(matches), "examples": [str(m) for m in examples]},
        )


@dataclass
class StaleMarkerRule(Rule):
    """Fires an Alert if the most recent marker line in the tail is older than max_age_seconds.

    Assumes the job writes a marker like ``[CRON RUN END] 2026-07-08T12:34:56``
    at the end of every successful run. This rule extracts an ISO 8601 timestamp
    from the last marker line and compares to `now`.
    """

    reason: str
    marker: str
    max_age_seconds: int

    _ISO_RE = re.compile(
        r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})"
    )

    def evaluate(self, log_tail: str, now: float) -> Alert | None:
        marker_lines = [line for line in log_tail.splitlines() if re.search(self.marker, line)]
        if not marker_lines:
            return Alert(
                reason=self.reason,
                summary=f"No marker {self.marker!r} found in log tail",
                details={"max_age_seconds": self.max_age_seconds},
            )
        last_line = marker_lines[-1]
        m = self._ISO_RE.search(last_line)
        if not m:
            return None
        from datetime import datetime
        try:
            last_ts = datetime.fromisoformat(m.group(1).replace(" ", "T")).timestamp()
        except ValueError:
            return None
        age = now - last_ts
        if age <= self.max_age_seconds:
            return None
        return Alert(
            reason=self.reason,
            summary=f"Last marker {self.marker!r} is {int(age)}s old (limit {self.max_age_seconds}s)",
            details={"last_marker_line": last_line, "age_seconds": int(age)},
        )
