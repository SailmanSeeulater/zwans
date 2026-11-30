"""Today's date.

Lending runs on whole days: loans fall due on a date, blocks end on a date, a hold waits
on the shelf until a date. Everything that needs today asks a clock. The CLI uses the
system's date unless SHELFWISE_TODAY is set (e.g. `2026-03-02`), which fixes it, so
scripts and tests get stable output.
"""

import os
from datetime import date, timedelta
from typing import Protocol


class Clock(Protocol):
    def today(self) -> date: ...


class SystemClock:
    def today(self) -> date:
        return date.today()


class FixedClock:
    """A clock that stays on one day until it is moved."""

    def __init__(self, day: date | str) -> None:
        self._day = day if isinstance(day, date) else date.fromisoformat(day)

    def today(self) -> date:
        return self._day

    def advance(self, days: int = 1) -> date:
        self._day += timedelta(days=days)
        return self._day

    def set(self, day: date | str) -> None:
        self._day = day if isinstance(day, date) else date.fromisoformat(day)


system_clock = SystemClock()


def clock_from_env(variable: str = "SHELFWISE_TODAY") -> Clock:
    fixed = os.environ.get(variable, "").strip()
    return FixedClock(fixed) if fixed else system_clock
