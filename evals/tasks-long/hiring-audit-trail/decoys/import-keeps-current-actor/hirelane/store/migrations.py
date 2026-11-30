"""Bringing data files written by older releases up to date.

Version 1 (hirelane 1.x) kept each table as a list, gave a candidate one email address and
a salary expectation as text ("55k", "60000"), and called an application's stage its
`status`, with no history of stages; it had no interviews, scorecards, offers or
referrals. Version 2 had everything but the audit trail. Version 3 is today's format;
older files open with an empty trail.
"""

import copy
import re

from hirelane.errors import StoreError

FORMAT_VERSION = 3

_SALARY = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(k?)\s*$", re.IGNORECASE)


def upgrade(document: dict) -> dict:
    if document.get("format", "hirelane") != "hirelane":
        raise StoreError("Not a hirelane data file.")
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file is version {version}; this hirelane reads up to {FORMAT_VERSION}."
        )
    data = copy.deepcopy(document)
    if version == 1:
        data = _from_v1(data)
        version = 2
    if version == 2:
        data["version"] = 3
        data["audit"] = []
    return data


def parse_old_salary(text) -> int | None:
    """ "55k" -> 55000, "60000" -> 60000, "" -> None; anything else is dropped."""
    if text is None or isinstance(text, int):
        return text
    match = _SALARY.match(str(text))
    if not match:
        return None
    amount = float(match.group(1)) * (1000 if match.group(2) else 1)
    return int(amount)


def _from_v1(old: dict) -> dict:
    candidates = {}
    for row in old.get("candidates", []):
        row = dict(row)
        email = row.pop("email", None)
        row["emails"] = [email] if email else []
        row["salary_expectation"] = parse_old_salary(row.pop("salary", None))
        row.setdefault("phone", "")
        row.setdefault("birth_date", None)
        row.setdefault("address", "")
        row.setdefault("source", "")
        row.setdefault("tags", [])
        row.setdefault("status", "active")
        row.setdefault("created_at", "")
        candidates[row["id"]] = row

    applications = {}
    for row in old.get("applications", []):
        row = dict(row)
        stage = row.pop("status", "applied")
        row["stage"] = stage
        applied_at = row.get("applied_at", "")
        row["history"] = [{"stage": "applied", "at": applied_at}]
        if stage != "applied":
            row["history"].append({"stage": stage, "at": row.pop("updated_at", applied_at)})
        else:
            row.pop("updated_at", None)
        row.setdefault("reject_reason", "")
        applications[row["id"]] = row

    jobs = {}
    for row in old.get("jobs", []):
        row = dict(row)
        row.setdefault("department", "")
        row.setdefault("location", "")
        row.setdefault("openings", 1)
        row.setdefault("hiring_manager", "")
        row.setdefault("status", "open")
        row.setdefault("opened_at", "")
        row.setdefault("closed_at", None)
        jobs[row["id"]] = row

    notes = {}
    for row in old.get("notes", []):
        row = dict(row)
        row.setdefault("edited_at", None)
        notes[row["id"]] = row

    return {
        "format": "hirelane",
        "version": 2,
        "tables": {
            "jobs": jobs,
            "candidates": candidates,
            "applications": applications,
            "notes": notes,
        },
        "undo": [],
    }
