"""Time, as ISO 8601 strings in UTC ("2026-03-01T09:00:00Z").

Everything that records a time takes a clock: a callable returning the current time. The
CLI uses the system clock unless TASKFORGE_NOW is set, in which case time starts there and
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


def day_of(stamp: str) -> date:
    return parse(stamp).date()


def parse_date(text: str) -> date:
    return date.fromisoformat(text)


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

    def advance(self, seconds: int) -> None:
        self._next += timedelta(seconds=seconds)


def clock_from_env(variable: str = "TASKFORGE_NOW") -> Clock:
    start = os.environ.get(variable)
    return TickingClock(start) if start else system_clock


def add_seconds(stamp: str, seconds: int) -> str:
    return format_time(parse(stamp) + timedelta(seconds=seconds))


def days_between(earlier: str, later: str) -> int:
    """Whole days from one time to another (negative if `later` is earlier)."""
    return (day_of(later) - day_of(earlier)).days


def iso_week(stamp: str) -> str:
    year, week, _ = day_of(stamp).isocalendar()
    return f"{year}-W{week:02d}"


def week_starts(today: date, weeks: int) -> list[date]:
    """The Mondays of the last `weeks` weeks, oldest first, ending with this week's."""
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=n) for n in range(weeks - 1, -1, -1)]
