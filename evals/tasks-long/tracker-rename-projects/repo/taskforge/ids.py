"""Ids.

Projects are known by their key ("WEB"): two to ten capital letters or digits, starting
with a letter. Issues are the project key and a number ("WEB-12"); the numbers count up
per project (undoing the filing of an issue gives its number back). Everything
else has a short prefix naming the table and a number ("cm4", "m2", "f1", "wh3", "ob17", "ml9").
"""

import re

from taskforge.errors import InvalidValue

PREFIXES = {
    "comments": "cm",
    "milestones": "m",
    "filters": "f",
    "subscriptions": "wh",
    "outbox": "ob",
    "mail": "ml",
}

KEY = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
ISSUE = re.compile(r"^([A-Z][A-Z0-9]{1,9})-([1-9]\d*)$")
_ID = re.compile(r"^([A-Za-z]+)-?(\d+)$")


def normalize_key(text: str) -> str:
    return text.strip().upper()


def check_key(key: str) -> str:
    key = normalize_key(key)
    if not KEY.match(key):
        raise InvalidValue(
            f"{key!r} is not a valid project key (2-10 letters or digits, starting with a letter)."
        )
    return key


def issue_id(project_key: str, number: int) -> str:
    return f"{project_key}-{number}"


def split_issue_id(text: str) -> tuple[str, int]:
    match = ISSUE.match(text.strip().upper())
    if not match:
        raise InvalidValue(f"{text!r} is not an issue id (like WEB-12).")
    return match.group(1), int(match.group(2))


def normalize_issue_id(text: str) -> str:
    key, number = split_issue_id(text)
    return issue_id(key, number)


def split(record_id: str) -> tuple[str, int]:
    match = _ID.match(record_id)
    if not match:
        return record_id, 0
    return match.group(1), int(match.group(2))


def sort_key(record_id: str) -> tuple[str, int, str]:
    prefix, number = split(record_id)
    return prefix, number, record_id


def next_id(store, table: str) -> str:
    prefix = PREFIXES[table]
    highest = max((split(key)[1] for key in store.keys(table)), default=0)
    return f"{prefix}{highest + 1}"
