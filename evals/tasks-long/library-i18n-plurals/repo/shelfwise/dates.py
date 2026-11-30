"""Dates as the data file and the command line write them: ISO 8601 days."""

from datetime import date, timedelta


def iso(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def from_iso(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def add_days(day: date, days: int) -> date:
    return day + timedelta(days=days)


def days_between(earlier: date, later: date) -> int:
    return (later - earlier).days


def later_of(first: date | None, second: date | None) -> date | None:
    if first is None:
        return second
    if second is None:
        return first
    return max(first, second)
