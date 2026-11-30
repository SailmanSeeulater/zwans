"""Transfers: copies travelling between branches.

A copy goes on a transfer when it's returned somewhere other than its home branch (it
goes home), or when a hold at another branch needs it. While it travels its status is
`in_transit`; `receive` at the destination ends the transfer.
"""

from shelfwise import ids
from shelfwise.errors import StateError
from shelfwise.models import Copy, Transfer
from shelfwise.services.base import Service


class TransferService(Service):
    def __init__(self, ctx, catalogue, branches) -> None:
        super().__init__(ctx)
        self.catalogue = catalogue
        self.branches = branches

    def send(self, copy: Copy, to_branch: str, reason: str, hold_id: str | None = None) -> Transfer:
        transfer = Transfer(
            id=ids.next_id(self.store, "transfers"),
            copy_id=copy.id,
            from_branch=copy.branch,
            to_branch=to_branch,
            sent_on=self.today(),
            reason=reason,
            hold_id=hold_id,
        )
        self.store.put("transfers", transfer.to_row())
        self.catalogue.save_copy(copy.moved(status="in_transit"))
        self.bus.publish("transfer.sent", transfer.id, copy_id=copy.id)
        return transfer

    def open_for(self, copy_id: str) -> Transfer | None:
        for row in self.store.find("transfers", copy_id=copy_id):
            if row.get("received_on") is None:
                return Transfer.from_row(row)
        return None

    def receive(self, barcode: str, branch_ref: str) -> tuple[Transfer, Copy]:
        copy = self.catalogue.copy(barcode)
        branch = self.branches.get(branch_ref)
        transfer = self.open_for(copy.id)
        if copy.status != "in_transit" or transfer is None:
            raise StateError("error.not_in_transit", barcode=copy.barcode)
        if transfer.to_branch != branch.id:
            destination = self.branches.get(transfer.to_branch)
            raise StateError(
                "error.wrong_branch", barcode=copy.barcode, branch=destination.name
            )
        row = transfer.to_row()
        row["received_on"] = self.today().isoformat()
        self.store.put("transfers", row)
        arrived = copy.moved(branch=branch.id, status="available")
        self.catalogue.save_copy(arrived)
        self.bus.publish("transfer.received", transfer.id, copy_id=copy.id)
        return Transfer.from_row(row), arrived

    def in_transit(self) -> list[Transfer]:
        return [
            Transfer.from_row(row)
            for row in self.store.rows("transfers")
            if row.get("received_on") is None
        ]
