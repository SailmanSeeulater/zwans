"""Printing for the command line: plain lines, or JSON with `--json`.

Words come from the catalogues through the Translator the CLI made at the start
(`args.t`); copy and hold statuses are `status.copy.<status>` and `status.hold.<status>`.
"""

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
        raise InvalidValue("error.not_a_date", text=text) from None


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, default=str))


def day_arg(text: str | None, default: date) -> date:
    return parse_date(text) if text else default


def month_start(day: date) -> date:
    return day.replace(day=1)
