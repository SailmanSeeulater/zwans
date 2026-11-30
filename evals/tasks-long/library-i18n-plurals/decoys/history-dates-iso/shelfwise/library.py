"""`Library`: the one object the CLI, the importers, the jobs and the tests go through.

It owns the store, the event bus, the search index and the services, wires them
together, and runs every change as one undoable operation.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from shelfwise.clock import Clock, system_clock
from shelfwise.models import Policy
from shelfwise.errors import InvalidValue
from shelfwise.i18n import check_language
from shelfwise.index import SearchIndex
from shelfwise.models import Branch, Copy, Hold, Loan, Member, Notice, Title
from shelfwise.services.base import Context
from shelfwise.services.branches import BranchService
from shelfwise.services.catalogue import CatalogueService
from shelfwise.services.history import History
from shelfwise.services.holds import HoldService
from shelfwise.services.loans import Checkin, LoanService
from shelfwise.services.members import MemberService
from shelfwise.services.notices import NoticeService
from shelfwise.services.transfers import TransferService
from shelfwise.storage import Store


class Library:
    def __init__(self, store: Store, clock: Clock = system_clock) -> None:
        self.store = store
        self.clock = clock
        self.ctx = Context(store, clock)
        self.bus = self.ctx.bus
        self.history = History(store, clock)
        self.search_index = SearchIndex(store)

        self.branches = BranchService(self.ctx)
        self.catalogue = CatalogueService(self.ctx, self.branches)
        self.members = MemberService(self.ctx, self.branches)
        self.transfers = TransferService(self.ctx, self.catalogue, self.branches)
        self.holds = HoldService(
            self.ctx, self.catalogue, self.members, self.branches, self.transfers
        )
        self.loans = LoanService(
            self.ctx, self.catalogue, self.members, self.branches, self.holds
        )
        self.notices = NoticeService(self.ctx, self.members, self.catalogue, self.branches)

        self.notices.attach()
        self.search_index.attach(self.bus)
        self.search_index.rebuild()

    @classmethod
    def memory(cls, clock: Clock = system_clock) -> "Library":
        return cls(Store.memory(), clock)

    @classmethod
    def open(cls, path: str | Path, clock: Clock = system_clock) -> "Library":
        return cls(Store.open(Path(path)), clock)

    @property
    def path(self) -> Path | None:
        return self.store.path

    def save(self) -> Path:
        return self.store.save()

    def today(self):
        return self.clock.today()

    @contextmanager
    def operation(self, code: str) -> Iterator[None]:
        """Run a group of changes as one undo step; if anything fails, none of it sticks."""
        try:
            with self.history.operation(code):
                yield
        except Exception:
            if not self.history.busy:
                self.search_index.rebuild()
            raise

    # -- the library itself -------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.ctx.library_name

    @property
    def policy(self) -> Policy:
        return self.ctx.policy

    def rename(self, name: str) -> None:
        if not name.strip():
            raise InvalidValue("error.library_needs_name")
        with self.operation("rename_library"):
            settings = self.ctx.settings
            settings["name"] = name.strip()
            self.ctx.save_settings(settings)

    @property
    def default_language(self) -> str:
        return self.ctx.default_language

    def set_default_language(self, language: str) -> str:
        check_language(language)
        with self.operation("set_language"):
            settings = self.ctx.settings
            settings["language"] = language
            self.ctx.save_settings(settings)
        return language

    def set_policy(self, name: str, value: str | int) -> Policy:
        with self.operation("set_policy"):
            policy = self.ctx.policy.with_value(name, value)
            settings = self.ctx.settings
            settings["policy"] = policy.to_dict()
            self.ctx.save_settings(settings)
            return policy

    # -- branches -----------------------------------------------------------------------

    def add_branch(self, code: str, name: str) -> Branch:
        with self.operation("add_branch"):
            return self.branches.create(code, name)

    def branch(self, ref: str) -> Branch:
        return self.branches.get(ref)

    def close_branch(self, ref: str) -> Branch:
        with self.operation("close_branch"):
            return self.branches.set_open(ref, False)

    def open_branch(self, ref: str) -> Branch:
        with self.operation("open_branch"):
            return self.branches.set_open(ref, True)

    # -- catalogue ----------------------------------------------------------------------

    def add_title(self, title: str, **details) -> Title:
        with self.operation("add_title"):
            return self.catalogue.add_title(title, **details)

    def edit_title(self, title_id: str, **changes) -> Title:
        with self.operation("edit_title"):
            return self.catalogue.edit_title(title_id, **changes)

    def title(self, title_id: str) -> Title:
        return self.catalogue.title(title_id)

    def add_copy(self, title_id: str, branch: str, barcode: str | None = None) -> Copy:
        with self.operation("add_copy"):
            return self.catalogue.add_copy(title_id, branch, barcode)

    def copy(self, ref: str) -> Copy:
        return self.catalogue.copy(ref)

    def mark_lost(self, ref: str) -> Copy:
        with self.operation("copy_lost"):
            return self.catalogue.mark_lost(ref)

    def withdraw(self, ref: str) -> Copy:
        with self.operation("withdraw_copy"):
            return self.catalogue.withdraw(ref)

    def search(self, text: str) -> list[Title]:
        return [self.catalogue.title(title_id) for title_id in self.search_index.search(text)]

    def availability(self, title_id: str) -> tuple[int, int]:
        """(copies on the shelf now, copies that can be lent at all)."""
        lendable = self.catalogue.lendable(title_id)
        return sum(1 for c in lendable if c.status == "available"), len(lendable)

    # -- members ------------------------------------------------------------------------

    def add_member(
        self,
        name: str,
        card: str,
        email: str = "",
        branch: str | None = None,
        language: str | None = None,
    ) -> Member:
        with self.operation("add_member"):
            return self.members.register(name, card, email, branch, language)

    def member(self, ref: str) -> Member:
        return self.members.get(ref)

    def update_member(self, ref: str, **changes) -> Member:
        with self.operation("edit_member"):
            return self.members.update(ref, **changes)

    def member_leaves(self, ref: str) -> Member:
        with self.operation("member_leaves"):
            member = self.members.get(ref)
            left = self.members.leave(ref, len(self.loans.of_member(member.id)))
            for hold in self.holds.of_member(member.id):
                self.holds.cancel(hold.id)
            return left

    def unblock(self, ref: str) -> Member:
        with self.operation("unblock"):
            return self.members.unblock(ref)

    # -- lending ------------------------------------------------------------------------

    def checkout(self, barcode: str, member: str) -> Loan:
        with self.operation("checkout"):
            return self.loans.checkout(barcode, member)

    def renew(self, barcode: str) -> Loan:
        with self.operation("renew"):
            return self.loans.renew(barcode)

    def checkin(self, barcode: str, branch: str) -> Checkin:
        with self.operation("checkin"):
            return self.loans.checkin(barcode, branch)

    def loans_of(self, member: str, include_returned: bool = False) -> list[Loan]:
        return self.loans.of_member(self.members.get(member).id, include_returned)

    def place_hold(self, title_id: str, member: str, pickup: str) -> Hold:
        with self.operation("place_hold"):
            return self.holds.place(title_id, member, pickup)

    def cancel_hold(self, hold_id: str) -> Hold:
        with self.operation("cancel_hold"):
            return self.holds.cancel(hold_id)

    def hold(self, hold_id: str) -> Hold:
        return self.holds.get(hold_id)

    def holds_of(self, member: str) -> list[Hold]:
        return self.holds.of_member(self.members.get(member).id)

    def queue(self, title_id: str) -> list[Hold]:
        self.catalogue.title(title_id)
        return self.holds.queue(title_id)

    def receive(self, barcode: str, branch: str):
        with self.operation("receive"):
            transfer, copy = self.transfers.receive(barcode, branch)
            return self.holds.arrived(transfer, copy)

    # -- notices and history -------------------------------------------------------------

    def notices_of(self, member: str | None = None) -> list[Notice]:
        member_id = self.members.get(member).id if member else None
        return self.notices.all(member_id)

    def undo(self) -> str:
        code = self.history.undo()
        self.search_index.rebuild()
        return code
