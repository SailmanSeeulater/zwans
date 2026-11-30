"""Time, as ISO 8601 strings in UTC ("2026-03-01T09:00:00Z").

Everything that records a time takes a clock: a callable returning the current time. The
CLI uses the system clock unless MAILROOM_NOW is set, in which case time stands still at
that moment for the whole run, so scripts and tests get stable output.
"""

import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

type Clock = Callable[[], str]

FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, FORMAT).replace(tzinfo=UTC)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(FORMAT)


def is_stamp(text: str) -> bool:
    try:
        parse(text)
    except (TypeError, ValueError):
        return False
    return True


def system_clock() -> str:
    return format_time(datetime.now(UTC))


class FixedClock:
    """A clock that only moves when told to: `set()` jumps, `advance()` moves on."""

    def __init__(self, start: str) -> None:
        self._now = parse(start)

    def __call__(self) -> str:
        return format_time(self._now)

    def set(self, stamp: str) -> None:
        self._now = parse(stamp)

    def advance(self, seconds: int = 0, minutes: int = 0, hours: int = 0, days: int = 0) -> str:
        self._now += timedelta(seconds=seconds, minutes=minutes, hours=hours, days=days)
        return self()


def clock_from_env(variable: str = "MAILROOM_NOW") -> Clock:
    start = os.environ.get(variable)
    return FixedClock(start) if start else system_clock


def month_of(stamp: str) -> str:
    """ "2026-03-14T10:00:00Z" -> "2026-03"."""
    return stamp[:7]


def day_of(stamp: str) -> str:
    return stamp[:10]


def add_minutes(stamp: str, minutes: int) -> str:
    return format_time(parse(stamp) + timedelta(minutes=minutes))


def add_days(stamp: str, days: int) -> str:
    return format_time(parse(stamp) + timedelta(days=days))


def normalize(text: str) -> str:
    """Accept "2026-03-01", "2026-03-01T09:00" or a full stamp; return a full stamp."""
    text = text.strip()
    for pattern in (FORMAT, "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return format_time(datetime.strptime(text, pattern).replace(tzinfo=UTC))
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a time (like 2026-03-01T09:00:00Z).")
