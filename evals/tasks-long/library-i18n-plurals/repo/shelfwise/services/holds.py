"""Holds: members queueing for a title.

Holds on a title form a queue in the order they were placed. When a copy comes free (it's
returned, a hold on it is cancelled or expires, or it arrives from another branch), it
goes to the first waiting hold: onto the hold shelf if it's already at that hold's pickup
branch, otherwise on a transfer there. A copy nobody is waiting for goes back to its home
branch, or onto the shelf if it's home already.

A hold that's ready waits on the hold shelf for `hold_shelf_days`; the daily run expires
the ones nobody collected.
"""

from dataclasses import dataclass, replace

from shelfwise import ids
from shelfwise.dates import add_days
from shelfwise.errors import InvalidValue, NotFound, PolicyError, StateError
from shelfwise.models import Copy, Hold, Transfer
from shelfwise.services.base import Service


@dataclass(frozen=True)
class Route:
    """Where a freed copy went: "shelf", "hold_shelf" or "transfer"."""

    copy: Copy
    kind: str
    hold: Hold | None = None
    transfer: Transfer | None = None


class HoldService(Service):
    def __init__(self, ctx, catalogue, members, branches, transfers) -> None:
        super().__init__(ctx)
        self.catalogue = catalogue
        self.members = members
        self.branches = branches
        self.transfers = transfers

    def get(self, hold_id: str) -> Hold:
        row = self.store.get("holds", hold_id)
        if row is None:
            raise NotFound(f"No hold '{hold_id}'.")
        return Hold.from_row(row)

    def save(self, hold: Hold, event: str = "hold.updated") -> None:
        self.store.put("holds", hold.to_row())
        self.bus.publish(event, hold.id, member_id=hold.member_id, title_id=hold.title_id)

    def of_member(self, member_id: str, live_only: bool = True) -> list[Hold]:
        holds = [Hold.from_row(row) for row in self.store.find("holds", member_id=member_id)]
        return [h for h in holds if h.live or not live_only]

    def queue(self, title_id: str) -> list[Hold]:
        """The waiting holds on a title, first in line first."""
        waiting = [
            Hold.from_row(row)
            for row in self.store.find("holds", title_id=title_id, status="waiting")
        ]
        return sorted(waiting, key=lambda h: (h.placed_on, ids.sort_key(h.id)))

    def ahead_of(self, hold: Hold) -> int:
        queue = self.queue(hold.title_id)
        for position, waiting in enumerate(queue):
            if waiting.id == hold.id:
                return position
        return 0

    def place(self, title_id: str, member_ref: str, pickup_ref: str) -> Hold:
        title = self.catalogue.title(title_id)
        member = self.members.require_active(member_ref)
        self.members.require_unblocked(member)
        pickup = self.branches.require_open(pickup_ref)
        live = self.of_member(member.id)
        policy = self.ctx.policy
        if len(live) >= policy.max_holds:
            raise PolicyError(f"{member.name} already has {len(live)} holds, the most allowed.")
        if any(h.title_id == title.id for h in live):
            raise StateError(f"{member.name} already has a hold on {title.title}.")
        if not self.catalogue.lendable(title.id):
            raise InvalidValue(f"{title.title} has no copies that can be lent.")
        hold = Hold(
            id=ids.next_id(self.store, "holds"),
            title_id=title.id,
            member_id=member.id,
            pickup_branch=pickup.id,
            placed_on=self.today(),
        )
        self.save(hold, "hold.placed")
        self._fill_from_shelf(title.id)
        return self.get(hold.id)

    def _fill_from_shelf(self, title_id: str) -> None:
        """Give copies sitting on the shelf to waiting holds, nearest copy first."""
        for hold in self.queue(title_id):
            free = [c for c in self.catalogue.copies_of(title_id) if c.status == "available"]
            if not free:
                return
            here = [c for c in free if c.branch == hold.pickup_branch]
            self._assign(hold, (here or free)[0])

    def _assign(self, hold: Hold, copy: Copy) -> Route:
        if copy.branch == hold.pickup_branch:
            ready = replace(
                hold,
                status="ready",
                copy_id=copy.id,
                ready_until=add_days(self.today(), self.ctx.policy.hold_shelf_days),
            )
            self.catalogue.save_copy(copy.moved(status="on_hold_shelf"))
            self.save(ready, "hold.ready")
            return Route(self.catalogue.copy(copy.id), "hold_shelf", hold=ready)
        transfer = self.transfers.send(copy, hold.pickup_branch, "hold", hold.id)
        travelling = replace(hold, status="in_transit", copy_id=copy.id)
        self.save(travelling)
        return Route(self.catalogue.copy(copy.id), "transfer", travelling, transfer)

    def route(self, copy: Copy) -> Route:
        """Send a copy that just came free (at copy.branch) where it's needed."""
        queue = self.queue(copy.title_id)
        if queue:
            return self._assign(queue[0], copy)
        if copy.branch != copy.home_branch:
            transfer = self.transfers.send(copy, copy.home_branch, "home")
            return Route(self.catalogue.copy(copy.id), "transfer", transfer=transfer)
        shelved = copy.moved(status="available")
        self.catalogue.save_copy(shelved)
        return Route(shelved, "shelf")

    def arrived(self, transfer: Transfer, copy: Copy) -> Route:
        if transfer.hold_id:
            hold = self.get(transfer.hold_id)
            if hold.status == "in_transit":
                return self._assign(hold, copy)
        return self.route(copy)

    def collect(self, copy: Copy, member_id: str) -> Hold:
        for row in self.store.find("holds", copy_id=copy.id, status="ready"):
            hold = Hold.from_row(row)
            if hold.member_id == member_id:
                collected = replace(hold, status="collected")
                self.save(collected)
                return collected
        raise StateError(f"{copy.barcode} is on the hold shelf for another member.")

    def cancel(self, hold_id: str) -> Hold:
        hold = self.get(hold_id)
        if not hold.live:
            raise StateError(f"Hold {hold.id} is no longer active.")
        cancelled = replace(hold, status="cancelled")
        self.save(cancelled)
        if hold.status == "ready" and hold.copy_id:
            self.route(self.catalogue.copy(hold.copy_id))
        return cancelled

    def expire(self) -> list[Hold]:
        today = self.today()
        expired: list[Hold] = []
        for row in self.store.find("holds", status="ready"):
            hold = Hold.from_row(row)
            if hold.ready_until is not None and hold.ready_until < today:
                gone = replace(hold, status="expired")
                self.save(gone, "hold.expired")
                expired.append(gone)
                if hold.copy_id:
                    self.route(self.catalogue.copy(hold.copy_id))
        return expired
