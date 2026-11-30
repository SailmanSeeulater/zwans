"""Time, as ISO 8601 strings in UTC ("2026-03-01T09:00:00Z").

Everything that records a time takes a clock: a callable returning the current time. The
CLI uses the system clock unless HIRELANE_NOW is set, in which case time starts there and
moves on by one second per reading, so scripts and tests get stable output.
"""

import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from hirelane.errors import InvalidValue

type Clock = Callable[[], str]

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, FORMAT).replace(tzinfo=UTC)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(FORMAT)


def check_time(text: str) -> str:
    """Accept "2026-03-01T09:00:00Z" or "2026-03-01 09:00" and return the first form."""
    text = text.strip()
    for pattern in (FORMAT, "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return format_time(datetime.strptime(text, pattern).replace(tzinfo=UTC))
        except ValueError:
            continue
    raise InvalidValue(f"{text!r} is not a time (like 2026-03-01T09:00:00Z).")


def check_date(text: str | None) -> str | None:
    if text is None or text == "":
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except (TypeError, ValueError):
        raise InvalidValue(f"{text!r} is not a date (YYYY-MM-DD).") from None


def system_clock() -> str:
    return format_time(datetime.now(UTC))


class TickingClock:
    """Starts at `start` and moves on by `step` seconds every time it is read."""

    def __init__(self, start: str, step: int = 1) -> None:
        self._next = parse(start)
        self._step = timedelta(seconds=step)

    def __call__(self) -> str:
        now = self._next
        self._next += self._step
        return format_time(now)


class FixedClock:
    """Says the same time until told to move on; handy for the scheduled jobs."""

    def __init__(self, now: str) -> None:
        self.now = now

    def __call__(self) -> str:
        return self.now

    def advance(self, *, days: float = 0, hours: float = 0, minutes: float = 0) -> None:
        self.now = format_time(parse(self.now) + timedelta(days=days, hours=hours, minutes=minutes))


def clock_from_env(variable: str = "HIRELANE_NOW") -> Clock:
    start = os.environ.get(variable)
    return TickingClock(start) if start else system_clock


def add_minutes(stamp: str, minutes: float) -> str:
    return format_time(parse(stamp) + timedelta(minutes=minutes))


def days_between(earlier: str, later: str) -> float:
    return (parse(later) - parse(earlier)).total_seconds() / 86400


def hours_between(earlier: str, later: str) -> float:
    return (parse(later) - parse(earlier)).total_seconds() / 3600
