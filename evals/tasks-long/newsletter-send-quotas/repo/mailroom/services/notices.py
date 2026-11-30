"""Notices: things an account's owner should hear about, kept in the data file.

Kinds today: "campaign.sent" ({"campaign", "recipients"}), "campaign.resent" (the same),
"import.finished" ({"list", "added", "updated", "skipped"}) and "bounce.alert"
({"campaign", "bounced", "sent"}). Notices are not part of undo.
"""

from mailroom import ids
from mailroom.models import Notice
from mailroom.services.base import Service


class NoticeService(Service):
    def post(self, account_id: str, kind: str, data: dict) -> Notice:
        notice = Notice(
            id=ids.next_id(self.store, "notices"),
            account_id=account_id,
            kind=kind,
            at=self.clock(),
            data=dict(data),
        )
        self.store.put("notices", notice.to_row())
        self.emit("notice.posted", account_id, notice.to_row())
        return notice

    def for_account(self, account_id: str, kind: str | None = None) -> list[Notice]:
        return [
            Notice.from_row(row)
            for row in self.store.find("notices", account_id=account_id)
            if kind is None or row["kind"] == kind
        ]

    def clear(self, account_id: str) -> int:
        doomed = [row["id"] for row in self.store.find("notices", account_id=account_id)]
        for key in doomed:
            self.store.delete("notices", key)
        return len(doomed)
