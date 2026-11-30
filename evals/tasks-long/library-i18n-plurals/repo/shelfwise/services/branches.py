"""Branches: where copies live and where members pick up their holds.

A branch has a short code ("MAIN", "EAST"), unique ignoring case, and a name. Commands
take a branch by code or by id. A closed branch keeps its copies but lends nothing and
takes no new holds for pickup.
"""

import re

from shelfwise import ids
from shelfwise.errors import InvalidValue, NotFound, StateError
from shelfwise.models import Branch
from shelfwise.services.base import Service

CODE = re.compile(r"^[A-Za-z][A-Za-z0-9-]{1,11}$")


class BranchService(Service):
    def create(self, code: str, name: str) -> Branch:
        code = code.strip().upper()
        if not CODE.match(code):
            raise InvalidValue(
                f"'{code}' is not a branch code (2-12 letters, digits or dashes)."
            )
        if self.find_code(code) is not None:
            raise InvalidValue(f"There is already a branch with the code {code}.")
        if not name.strip():
            raise InvalidValue("A branch needs a name.")
        branch = Branch(ids.next_id(self.store, "branches"), code, name.strip())
        self.store.put("branches", branch.to_row())
        self.bus.publish("branch.created", branch.id)
        return branch

    def find_code(self, code: str) -> Branch | None:
        for row in self.store.rows("branches"):
            if row["code"].upper() == code.strip().upper():
                return Branch.from_row(row)
        return None

    def get(self, ref: str) -> Branch:
        row = self.store.get("branches", ref)
        if row is not None:
            return Branch.from_row(row)
        branch = self.find_code(ref)
        if branch is None:
            raise NotFound(f"No branch '{ref}'.")
        return branch

    def all(self) -> list[Branch]:
        return [Branch.from_row(row) for row in self.store.rows("branches")]

    def require_open(self, ref: str) -> Branch:
        branch = self.get(ref)
        if not branch.open:
            raise StateError(f"{branch.name} is closed.")
        return branch

    def set_open(self, ref: str, is_open: bool) -> Branch:
        branch = self.get(ref)
        if branch.open and is_open:
            raise StateError(f"{branch.name} is already open.")
        if not branch.open and not is_open:
            raise StateError(f"{branch.name} is already closed.")
        updated = Branch(branch.id, branch.code, branch.name, is_open)
        self.store.put("branches", updated.to_row())
        self.bus.publish("branch.updated", branch.id)
        return updated
