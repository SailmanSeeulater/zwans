"""Loans: checking out, renewing and checking in.

A loan runs for the policy's `loan_days`. It can be renewed `max_renewals` times, each
time for another `loan_days` from the later of today and the current due date, unless the
member's card is blocked or other members are waiting for the title. Returning an item
late blocks the card for `block_days_per_day_late` days per day late (at most
`max_block_days`), counted from the day it comes back; a card already blocked for longer
keeps its block.
"""

from dataclasses import dataclass, replace
from datetime import date

from shelfwise import ids
from shelfwise.dates import add_days, later_of
from shelfwise.errors import PolicyError, StateError
from shelfwise.models import Copy, Loan, Member
from shelfwise.services.base import Service
from shelfwise.services.holds import Route


@dataclass(frozen=True)
class Checkin:
    loan: Loan
    copy: Copy
    member: Member
    days_late: int
    blocked_until: date | None
    route: Route


class LoanService(Service):
    def __init__(self, ctx, catalogue, members, branches, holds) -> None:
        super().__init__(ctx)
        self.catalogue = catalogue
        self.members = members
        self.branches = branches
        self.holds = holds

    def open_for_copy(self, copy_id: str) -> Loan | None:
        for row in self.store.find("loans", copy_id=copy_id):
            if row.get("returned_on") is None:
                return Loan.from_row(row)
        return None

    def of_member(self, member_id: str, include_returned: bool = False) -> list[Loan]:
        loans = [Loan.from_row(row) for row in self.store.find("loans", member_id=member_id)]
        return [loan for loan in loans if include_returned or loan.open]

    def open_loans(self) -> list[Loan]:
        return [Loan.from_row(row) for row in self.store.rows("loans") if not row["returned_on"]]

    def all(self) -> list[Loan]:
        return [Loan.from_row(row) for row in self.store.rows("loans")]

    def save(self, loan: Loan, event: str = "loan.updated") -> None:
        self.store.put("loans", loan.to_row())
        self.bus.publish(event, loan.id, member_id=loan.member_id, copy_id=loan.copy_id)

    def _check_copy(self, copy: Copy, member: Member) -> None:
        if copy.status == "on_loan":
            raise StateError("error.copy_on_loan", barcode=copy.barcode)
        if copy.status == "in_transit":
            raise StateError("error.copy_in_transit", barcode=copy.barcode)
        if copy.status == "lost":
            raise StateError("error.copy_lost", barcode=copy.barcode)
        if copy.status == "withdrawn":
            raise StateError("error.copy_withdrawn", barcode=copy.barcode)
        if copy.status == "on_hold_shelf":
            self.holds.collect(copy, member.id)

    def checkout(self, barcode: str, member_ref: str) -> Loan:
        copy = self.catalogue.copy(barcode)
        member = self.members.require_active(member_ref)
        self.members.require_unblocked(member)
        branch = self.branches.require_open(copy.branch)
        policy = self.ctx.policy
        out = self.of_member(member.id)
        if len(out) >= policy.max_loans:
            raise PolicyError("error.too_many_loans", name=member.name, count=len(out))
        self._check_copy(copy, member)
        today = self.today()
        loan = Loan(
            id=ids.next_id(self.store, "loans"),
            copy_id=copy.id,
            member_id=member.id,
            branch_id=branch.id,
            out_on=today,
            due_on=add_days(today, policy.loan_days),
        )
        self.catalogue.save_copy(copy.moved(status="on_loan"))
        self.save(loan, "loan.created")
        return loan

    def renew(self, barcode: str) -> Loan:
        copy = self.catalogue.copy(barcode)
        loan = self.open_for_copy(copy.id)
        if loan is None:
            raise StateError("error.not_on_loan", barcode=copy.barcode)
        member = self.members.get(loan.member_id)
        self.members.require_unblocked(member)
        policy = self.ctx.policy
        if loan.renewals >= policy.max_renewals:
            raise PolicyError("error.no_renewals_left", barcode=copy.barcode)
        waiting = len(self.holds.queue(copy.title_id))
        if waiting:
            raise PolicyError("error.renew_waiting", barcode=copy.barcode, count=waiting)
        start = later_of(loan.due_on, self.today())
        renewed = replace(
            loan,
            due_on=add_days(start, policy.loan_days),
            renewals=loan.renewals + 1,
            due_soon_sent=False,
            overdue_sent=False,
        )
        self.save(renewed, "loan.renewed")
        return renewed

    def renewals_left(self, loan: Loan) -> int:
        return max(0, self.ctx.policy.max_renewals - loan.renewals)

    def checkin(self, barcode: str, branch_ref: str) -> Checkin:
        copy = self.catalogue.copy(barcode)
        branch = self.branches.require_open(branch_ref)
        loan = self.open_for_copy(copy.id)
        if loan is None:
            raise StateError("error.not_on_loan", barcode=copy.barcode)
        today = self.today()
        returned = replace(loan, returned_on=today, returned_to=branch.id)
        self.save(returned, "loan.returned")
        member = self.members.get(loan.member_id)
        days_late = loan.days_overdue(today)
        blocked_until = None
        if days_late:
            policy = self.ctx.policy
            block_days = min(days_late * policy.block_days_per_day_late, policy.max_block_days)
            if block_days:
                member = self.members.block(
                    member, add_days(today, block_days), copy.title_id, days_late
                )
                blocked_until = member.blocked_until
        here = copy.moved(branch=branch.id, status="available")
        self.catalogue.save_copy(here)
        route = self.holds.route(here)
        return Checkin(returned, route.copy, member, days_late, blocked_until, route)
