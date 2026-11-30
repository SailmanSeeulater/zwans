"""Plan limits: counting subscribers and messages, refusing what doesn't fit, warning at 80%.

The subscriber count is worked out from the subscribers table (pending and active ones,
on all of the account's lists). Messages are counted as they are queued, in the usage
table, one row per account and UTC month:

    {"id": "a1:2026-03", "account_id": "a1", "month": "2026-03", "messages": 40}

The usage table is not part of undo, so undoing a send gives nothing back.

`adding_subscribers` and `sending` wrap one operation: they refuse it up front if it
wouldn't fit, and afterwards post a "quota.warning" notice if it took the count from
below 80% of the limit to 80% or more.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from mailroom.clock import month_of
from mailroom.errors import QuotaExceeded
from mailroom.models import Message
from mailroom.services.base import Service


def crossed(before: int, after: int, allowed: int | None) -> bool:
    """True when the count went from below 80% of the limit to 80% or more."""
    if allowed is None:
        return False
    return before * 5 < allowed * 4 <= after * 5


class QuotaService(Service):
    def __init__(self, *args, accounts, notices) -> None:
        super().__init__(*args)
        self.accounts = accounts
        self.notices = notices

    def limit(self, account_id: str, name: str) -> int | None:
        return self.accounts.limits(account_id)[name]

    # -- subscribers --------------------------------------------------------------------

    def subscriber_count(self, account_id: str) -> int:
        return sum(
            1
            for row in self.store.find("subscribers", account_id=account_id)
            if row["status"] in ("pending", "active")
        )

    def check_subscribers(self, account_id: str, requested: int) -> int:
        allowed = self.limit(account_id, "subscribers")
        used = self.subscriber_count(account_id)
        if requested > 0 and allowed is not None and used + requested > allowed:
            raise QuotaExceeded("subscribers", used, allowed, requested)
        return used

    @contextmanager
    def adding_subscribers(self, account_id: str, requested: int) -> Iterator[None]:
        allowed = self.limit(account_id, "subscribers")
        before = self.check_subscribers(account_id, requested)
        yield
        after = self.subscriber_count(account_id)
        if crossed(before, after, allowed):
            self.warn(account_id, "subscribers", after, allowed, None)

    # -- messages -----------------------------------------------------------------------

    def messages_used(self, account_id: str, month: str) -> int:
        row = self.store.get("usage", f"{account_id}:{month}")
        return row["messages"] if row else 0

    def check_messages(self, account_id: str, requested: int, month: str) -> int:
        allowed = self.limit(account_id, "messages")
        used = self.messages_used(account_id, month)
        if requested > 0 and allowed is not None and used + requested > allowed:
            raise QuotaExceeded("messages", used, allowed, requested)
        return used

    def fits(self, account_id: str, month: str, requested: int = 1) -> bool:
        allowed = self.limit(account_id, "messages")
        return allowed is None or self.messages_used(account_id, month) + requested <= allowed

    @contextmanager
    def sending(self, account_id: str, requested: int, month: str) -> Iterator[None]:
        before = self.check_messages(account_id, requested, month)
        yield
        self.after_sending(account_id, month, before)

    def after_sending(self, account_id: str, month: str, before: int) -> None:
        allowed = self.limit(account_id, "messages")
        after = self.messages_used(account_id, month)
        if crossed(before, after, allowed):
            self.warn(account_id, "messages", after, allowed, month)

    def count(self, message: Message) -> None:
        """Count a message just put in the outbox (confirmations never count)."""
        if message.kind in ("confirmation", "test"):
            return
        month = month_of(message.queued_at)
        key = f"{message.account_id}:{month}"
        row = self.store.get("usage", key) or {
            "id": key,
            "account_id": message.account_id,
            "month": month,
            "messages": 0,
        }
        row["messages"] += 1
        self.store.put("usage", row)

    # -- warnings and usage -------------------------------------------------------------

    def warn(
        self, account_id: str, limit: str, used: int, allowed: int | None, period: str | None
    ) -> None:
        self.notices.post(
            account_id,
            "quota.warning",
            {"limit": limit, "used": used, "allowed": allowed, "period": period},
        )

    def usage(self, account_id: str) -> dict:
        account = self.accounts.get(account_id)
        limits = self.accounts.limits(account_id)
        period = month_of(self.clock())
        return {
            "account": account.id,
            "plan": account.plan,
            "period": period,
            "subscribers": {
                "used": self.subscriber_count(account_id),
                "allowed": limits["subscribers"],
            },
            "messages": {
                "used": self.messages_used(account_id, period),
                "allowed": limits["messages"],
            },
            "api_per_minute": {"allowed": limits["api_per_minute"]},
        }
