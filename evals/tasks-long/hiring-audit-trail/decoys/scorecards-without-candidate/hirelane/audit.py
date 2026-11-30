"""The audit trail: who changed what, and when.

While an operation runs, the trail watches the store and keeps the first "before" image of
every row it touches (like the undo log). When the outermost operation finishes, every
audited row whose row now differs from its before image gets one entry, with the
operation's action and actor and a diff of the fields that changed. Sensitive fields are
redacted before anything is kept, so their values never reach the trail.

Entries are plain dicts in `store.audit`, saved in the data file; `AuditEntry` is the
read-only form `Hirelane.audit()` hands out.
"""

import copy
from collections.abc import Iterator
from contextlib import contextmanager

from hirelane import ids
from hirelane.clock import Clock
from hirelane.errors import HirelaneError
from hirelane.models import AuditEntry
from hirelane.store import Store

__all__ = ["AuditEntry", "AuditTrail", "check_actor", "forget_in_trail", "personal_strings"]

RECORD_TYPES = {
    "jobs": "job",
    "candidates": "candidate",
    "applications": "application",
    "interviews": "interview",
    "scorecards": "scorecard",
    "offers": "offer",
    "notes": "note",
    "referrals": "referral",
}
ORDER = list(RECORD_TYPES)

SENSITIVE = {
    "candidates": frozenset({"phone", "birth_date", "address", "salary_expectation"}),
    "offers": frozenset({"salary"}),
}

REDACTED = "[redacted]"
FORGOTTEN = "[forgotten]"
DEFAULT_ACTOR = "unknown"


def check_actor(actor) -> str:
    if not isinstance(actor, str) or not actor.strip():
        raise HirelaneError("An actor needs a name.")
    return actor.strip()


def diff_rows(table: str, before: dict | None, after: dict | None) -> dict:
    before = before or {}
    after = after or {}
    sensitive = SENSITIVE.get(table, frozenset())
    diff = {}
    for field in sorted((set(before) | set(after)) - {"id"}):
        old, new = before.get(field), after.get(field)
        if old == new:
            continue
        if field in sensitive:
            diff[field] = [REDACTED, REDACTED]
        else:
            diff[field] = [copy.deepcopy(old), copy.deepcopy(new)]
    return diff


class AuditTrail:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.store = store
        self.clock = clock
        self._depth = 0
        self._action = ""
        self._actor = DEFAULT_ACTOR
        self._before: dict[tuple[str, str], dict | None] = {}

    @contextmanager
    def recording(self, action: str, actor: str) -> Iterator[None]:
        self._depth += 1
        if self._depth == 1:
            self._action, self._actor, self._before = action, actor, {}
            self.store.watch(self._record)
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            self._depth -= 1
            if self._depth == 0:
                self.store.unwatch(self._record)
                before, self._before = self._before, {}
                if not failed:
                    self._write(before)

    def _record(self, table: str, key: str, before: dict | None) -> None:
        if table in RECORD_TYPES:
            self._before.setdefault((table, key), before)

    def _write(self, before: dict[tuple[str, str], dict | None]) -> None:
        changes = []
        for (table, key), old in before.items():
            new = self.store.get(table, key)
            if old is None and new is None:
                continue
            diff = diff_rows(table, old, new)
            if not diff:
                continue
            change = "created" if old is None else "deleted" if new is None else "updated"
            changes.append((table, key, old, new, change, diff))
        if not changes:
            return
        changes.sort(key=lambda item: (ORDER.index(item[0]), ids.sort_key(item[1])))
        trail = self.store.audit
        op = max((entry["op"] for entry in trail), default=0) + 1
        seq = max((entry["seq"] for entry in trail), default=0)
        at = self.clock()
        for table, key, old, new, change, diff in changes:
            seq += 1
            trail.append(
                {
                    "seq": seq,
                    "op": op,
                    "at": at,
                    "actor": self._actor,
                    "action": self._action,
                    "record_type": RECORD_TYPES[table],
                    "record_id": key,
                    "candidate": self._candidate_of(table, new or old or {}),
                    "change": change,
                    "diff": diff,
                }
            )

    def _candidate_of(self, table: str, row: dict) -> str | None:
        if table == "candidates":
            return row.get("id")
        if table in ("applications", "notes", "referrals"):
            return row.get("candidate_id")
        if table in ("interviews", "offers"):
            return self._application_candidate(row.get("application_id"))
        if table == "scorecards" and False:
            interview = self.store.get("interviews", row.get("interview_id") or "")
            if interview is None:
                return None
            return self._application_candidate(interview["application_id"])
        return None

    def _application_candidate(self, application_id: str | None) -> str | None:
        application = self.store.get("applications", application_id or "")
        return application["candidate_id"] if application else None

    def entries(
        self,
        record: str | None = None,
        candidate: str | None = None,
        actor: str | None = None,
        action: str | None = None,
        since: str | None = None,
    ) -> list[AuditEntry]:
        found = []
        for entry in sorted(self.store.audit, key=lambda e: e["seq"]):
            if record is not None and entry["record_id"] != record:
                continue
            if candidate is not None and entry["candidate"] != candidate:
                continue
            if actor is not None and entry["actor"] != actor:
                continue
            if action is not None and entry["action"] != action:
                continue
            if since is not None and entry["at"] < since:
                continue
            found.append(AuditEntry.from_dict(copy.deepcopy(entry)))
        return found


def audit_line(entry: AuditEntry) -> str:
    """SEQ AT ACTOR ACTION TYPE:ID CHANGE FIELDS: the names of the changed fields, never
    their values."""
    fields = ",".join(entry.diff)
    return (
        f"{entry.seq} {entry.at} {entry.actor} {entry.action} "
        f"{entry.record_type}:{entry.record_id} {entry.change} {fields}"
    )


def personal_strings(store: Store, candidate_id: str) -> set[str]:
    """The candidate's current name and addresses, and every earlier one the trail shows."""
    found: set[str] = set()
    row = store.get("candidates", candidate_id)
    if row is not None:
        found.add(row["name"])
        found.update(row["emails"])
    for entry in store.audit:
        if entry["record_type"] != "candidate" or entry["record_id"] != candidate_id:
            continue
        for value in entry["diff"].get("name", []):
            if isinstance(value, str):
                found.add(value)
        for value in entry["diff"].get("emails", []):
            if isinstance(value, list):
                found.update(item for item in value if isinstance(item, str))
    found.discard(FORGOTTEN)
    return found


def forget_in_trail(store: Store, candidate_id: str, strings: set[str]) -> None:
    def scrub(value):
        if isinstance(value, str) and value in strings:
            return FORGOTTEN
        if isinstance(value, list):
            return [FORGOTTEN if isinstance(i, str) and i in strings else i for i in value]
        return value

    for entry in store.audit:
        is_note = entry["record_type"] == "note" and entry["candidate"] == candidate_id
        for field, values in entry["diff"].items():
            if is_note and field == "text":
                entry["diff"][field] = [None if v is None else FORGOTTEN for v in values]
            else:
                entry["diff"][field] = [scrub(value) for value in values]
