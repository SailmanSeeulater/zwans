"""A small reference model of the plan limits, for the random histories.

It knows the subscribers (by id: account, list, address, status), the limits, the
monthly message counts and the warnings, straight from the README's rules. Undo restores
the subscribers and the limits, never the counts or the notices.
"""

import copy
from dataclasses import dataclass, field

DOUBLE = {"l2"}  # lists with double opt-in
LIST_ACCOUNT = {"l1": "a1", "l2": "a1", "l3": "a2"}
PLAN = {"subscribers": 250, "messages": 1000}


@dataclass
class State:
    subscribers: dict[str, dict] = field(default_factory=dict)  # id -> account/list/email/status
    limits: dict[str, dict[str, int]] = field(default_factory=dict)  # account -> overrides


class Model:
    def __init__(self) -> None:
        self.state = State(limits={"a1": {}, "a2": {}})
        self.usage: dict[tuple[str, str], int] = {}
        self.warnings: dict[str, list[dict]] = {"a1": [], "a2": []}
        self.undo_stack: list[State] = []

    # -- reading ------------------------------------------------------------------------

    def limit(self, account: str, name: str) -> int:
        return self.state.limits[account].get(name, PLAN[name])

    def count(self, account: str) -> int:
        return sum(
            1
            for s in self.state.subscribers.values()
            if s["account"] == account and s["status"] in ("pending", "active")
        )

    def used(self, account: str, month: str) -> int:
        return self.usage.get((account, month), 0)

    def on_list(self, list_id: str, email: str) -> str | None:
        for sid, s in self.state.subscribers.items():
            if s["list"] == list_id and s["email"] == email.lower():
                return sid
        return None

    def active_on(self, list_id: str) -> list[str]:
        return sorted(
            (
                sid
                for sid, s in self.state.subscribers.items()
                if s["list"] == list_id and s["status"] == "active"
            ),
            key=lambda sid: int(sid[1:]),
        )

    def usage_dict(self, account: str, month: str) -> dict:
        return {
            "account": account,
            "plan": "free",
            "period": month,
            "subscribers": {
                "used": self.count(account),
                "allowed": self.limit(account, "subscribers"),
            },
            "messages": {
                "used": self.used(account, month),
                "allowed": self.limit(account, "messages"),
            },
            "api_per_minute": {"allowed": 30},
        }

    # -- changing -----------------------------------------------------------------------

    def remember(self) -> None:
        """Push an undo step (the state before the change about to happen)."""
        self.undo_stack.append(copy.deepcopy(self.state))
        del self.undo_stack[:-50]

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.state = self.undo_stack.pop()
        return True

    def _warn(self, account: str, name: str, before: int, after: int, period: str | None) -> None:
        allowed = self.limit(account, name)
        if before * 5 < allowed * 4 <= after * 5:
            self.warnings[account].append(
                {"limit": name, "used": after, "allowed": allowed, "period": period}
            )

    def fits_subscribers(self, account: str, requested: int) -> bool:
        return requested == 0 or self.count(account) + requested <= self.limit(
            account, "subscribers"
        )

    def fits_messages(self, account: str, requested: int, month: str) -> bool:
        return requested == 0 or self.used(account, month) + requested <= self.limit(
            account, "messages"
        )

    def add_subscribers(self, list_id: str, emails: list[str], status: str) -> list[str]:
        """Add new subscribers (already checked); returns their ids."""
        account = LIST_ACCOUNT[list_id]
        before = self.count(account)
        self.remember()
        added = []
        for email in emails:
            # ids are one past the highest id in the table, so undone ones are given again
            highest = max((int(key[1:]) for key in self.state.subscribers), default=0)
            sid = f"s{highest + 1}"
            self.state.subscribers[sid] = {
                "account": account,
                "list": list_id,
                "email": email.lower(),
                "status": status,
            }
            added.append(sid)
        self._warn(account, "subscribers", before, self.count(account), None)
        return added

    def come_back(self, sid: str, status: str) -> None:
        account = self.state.subscribers[sid]["account"]
        before = self.count(account)
        self.remember()
        self.state.subscribers[sid]["status"] = status
        self._warn(account, "subscribers", before, self.count(account), None)

    def set_status(self, sid: str, status: str) -> None:
        self.remember()
        self.state.subscribers[sid]["status"] = status

    def send(self, account: str, count: int, month: str, undoable: bool) -> None:
        before = self.used(account, month)
        if undoable:
            self.remember()
        self.usage[(account, month)] = before + count
        self._warn(account, "messages", before, before + count, month)

    def set_limit(self, account: str, name: str, value: int | None) -> None:
        self.remember()
        if value is None:
            self.state.limits[account].pop(name, None)
        else:
            self.state.limits[account][name] = value
