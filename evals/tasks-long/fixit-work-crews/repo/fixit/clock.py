"""Time.

Records carry times as ISO 8601 strings in UTC ("2026-03-02T09:00:00Z"). Visits are booked
in whole minutes and written without seconds or zone ("2026-03-02T09:00"); they are UTC
too. Everything that records a time takes a clock: a callable returning the current time.
The CLI uses the system clock unless FIXIT_NOW is set, in which case time starts there and
moves on by one second per reading, so scripts and tests get stable output.
"""

import os
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

type Clock = Callable[[], str]

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
SLOT_FORMAT = "%Y-%m-%dT%H:%M"


def parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, FORMAT).replace(tzinfo=UTC)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(FORMAT)


def parse_slot(text: str) -> datetime:
    """ "2026-03-02T09:00" -> an aware datetime. Seconds and a trailing Z are tolerated."""
    text = text.strip().rstrip("Z")
    for layout in (SLOT_FORMAT, "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, layout).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"{text!r} is not a time like 2026-03-02T09:00.")


def format_slot(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(SLOT_FORMAT)


def slot_end(start: str, minutes: int) -> str:
    return format_slot(parse_slot(start) + timedelta(minutes=minutes))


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


def clock_from_env(variable: str = "FIXIT_NOW") -> Clock:
    start = os.environ.get(variable)
    return TickingClock(start) if start else system_clock


def add_hours(stamp: str, hours: float) -> str:
    return format_time(parse(stamp) + timedelta(hours=hours))


def hours_between(earlier: str, later: str) -> float:
    return (parse(later) - parse(earlier)).total_seconds() / 3600


def ical_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
