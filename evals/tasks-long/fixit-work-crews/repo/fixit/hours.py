"""Working hours.

A technician's hours map weekdays to a window, {"mon": "08:00-16:00", "tue": ...}; a day
that isn't listed is a day off. No hours at all (None) means "any time", which is what
on-call technicians have. A visit fits when it starts and ends inside the window of the
day it starts on.
"""

from datetime import datetime

from fixit.errors import ValidationError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _minutes(text: str) -> int:
    hours, _, minutes = text.strip().partition(":")
    try:
        value = int(hours) * 60 + int(minutes or 0)
    except ValueError:
        raise ValidationError(f"{text!r} is not a time of day like 08:30.") from None
    if not 0 <= value <= 24 * 60:
        raise ValidationError(f"{text!r} is not a time of day like 08:30.")
    return value


def parse_window(text: str) -> tuple[int, int]:
    start, sep, end = text.partition("-")
    if not sep:
        raise ValidationError(f"{text!r} is not a window like 08:00-16:00.")
    first, last = _minutes(start), _minutes(end)
    if last <= first:
        raise ValidationError(f"{text!r} ends before it starts.")
    return first, last


def parse_hours(spec: str | dict | None) -> dict[str, str] | None:
    """Accepts a dict, None, or text like "mon-fri 08:00-16:00, sat 09:00-12:00"."""
    if spec is None or spec == "":
        return None
    if isinstance(spec, dict):
        result = {}
        for day, window in spec.items():
            if day not in DAYS:
                raise ValidationError(f"{day!r} is not a weekday (mon..sun).")
            parse_window(window)
            result[day] = window
        return result
    result = {}
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        days, _, window = part.partition(" ")
        parse_window(window)
        first, dash, last = days.partition("-")
        if first not in DAYS or (dash and last not in DAYS):
            raise ValidationError(f"{days!r} is not a weekday or a range like mon-fri.")
        span = DAYS[DAYS.index(first) : DAYS.index(last) + 1] if dash else (first,)
        for day in span:
            result[day] = window.strip()
    return result


def fits(hours: dict[str, str] | None, start: datetime, minutes: int) -> bool:
    if hours is None:
        return True
    window = hours.get(DAYS[start.weekday()])
    if window is None:
        return False
    first, last = parse_window(window)
    begin = start.hour * 60 + start.minute
    return first <= begin and begin + minutes <= last


def describe(hours: dict[str, str] | None) -> str:
    if hours is None:
        return "any time"
    return ", ".join(f"{day} {hours[day]}" for day in DAYS if day in hours) or "never"
