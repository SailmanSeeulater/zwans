"""Time, as ISO 8601 strings in UTC ("2026-03-01T09:00:00Z"), and dates ("2026-03-01").

Everything that records a time takes a clock: a callable returning the current time. The
CLI uses the system clock unless FIELDBOOK_NOW is set, in which case time starts there and
moves on by one second per reading, so scripts and tests get stable output.
"""

import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

type Clock = Callable[[], str]

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, FORMAT).replace(tzinfo=UTC)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(FORMAT)


def system_clock() -> str:
    return format_time(datetime.now(UTC))


class FixedClock:
    """Always the same time."""

    def __init__(self, now: str) -> None:
        parse(now)
        self.now = now

    def __call__(self) -> str:
        return self.now


class TickingClock:
    """Starts at `start` and moves on by `step` seconds every time it is read."""

    def __init__(self, start: str, step: int = 1) -> None:
        self._next = parse(start)
        self._step = timedelta(seconds=step)

    def __call__(self) -> str:
        now = self._next
        self._next += self._step
        return format_time(now)


def clock_from_env(variable: str = "FIELDBOOK_NOW") -> Clock:
    start = os.environ.get(variable)
    return TickingClock(start) if start else system_clock


def today(clock: Clock) -> str:
    return clock()[:10]


def check_date(text: str | None, what: str = "date") -> str | None:
    """A date as YYYY-MM-DD, or None; anything else is a ValueError naming `what`."""
    if text is None or text == "":
        return None
    try:
        return date.fromisoformat(str(text)).isoformat()
    except ValueError:
        raise ValueError(f"{what} must be a date as YYYY-MM-DD, not {text!r}") from None


def days_between(first: str, second: str) -> int:
    return (date.fromisoformat(second) - date.fromisoformat(first)).days


def add_days(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()
