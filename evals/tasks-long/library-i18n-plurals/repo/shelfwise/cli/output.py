"""Printing for the command line: plain lines, or JSON with `--json`."""

import json
import sys
from datetime import date

from shelfwise.errors import InvalidValue


def parse_date(text: str | date) -> date:
    if isinstance(text, date):
        return text
    try:
        return date.fromisoformat(text.strip())
    except (AttributeError, ValueError):
        raise InvalidValue(f"Not a date: '{text}' (use YYYY-MM-DD).") from None


COPY_STATUS = {
    "available": "on the shelf",
    "on_loan": "on loan",
    "in_transit": "in transit",
    "on_hold_shelf": "on the hold shelf",
    "lost": "lost",
    "withdrawn": "withdrawn",
}

HOLD_STATUS = {
    "waiting": "waiting",
    "in_transit": "on its way",
    "ready": "ready for pickup",
    "collected": "collected",
    "cancelled": "cancelled",
    "expired": "expired",
}


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, default=str))


def day_arg(text: str | None, default: date) -> date:
    return parse_date(text) if text else default


def month_start(day: date) -> date:
    return day.replace(day=1)
