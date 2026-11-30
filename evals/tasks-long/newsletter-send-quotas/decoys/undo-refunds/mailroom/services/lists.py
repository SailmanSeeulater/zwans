"""Mailing lists, and copying subscribers from one list to another."""

from mailroom import emails, ids
from mailroom.errors import Invalid, NotFound
from mailroom.models import MailingList, Subscriber
from mailroom.services.base import Service


class ListService(Service):
    def __init__(self, *args, accounts, index, quotas) -> None:
        super().__init__(*args)
        self.accounts = accounts
        self.index = index
        self.quotas = quotas

    def create(
        self,
        account_id: str,
        name: str,
        double_opt_in: bool = False,
        from_name: str = "",
        from_email: str = "",
    ) -> MailingList:
        self.accounts.get(account_id)
        name = name.strip()
        if not name:
            raise Invalid("A list needs a name.")
        if any(
            row["name"].lower() == name.lower()
            for row in self.store.find("lists", account_id=account_id)
        ):
            raise Invalid(f"There is already a list called {name!r}.")
        mailing_list = MailingList(
            id=ids.next_id(self.store, "lists"),
            account_id=account_id,
            name=name,
            double_opt_in=double_opt_in,
            from_name=from_name,
            from_email=emails.check(from_email) if from_email else "",
            created_at=self.clock(),
        )
        self.store.put("lists", mailing_list.to_row())
        self.emit("list.created", account_id, mailing_list.to_row())
        return mailing_list

    def get(self, list_id: str) -> MailingList:
        row = self.store.get("lists", list_id)
        if row is None:
            raise NotFound("list", list_id)
        return MailingList.from_row(row)

    def for_account(self, account_id: str) -> list[MailingList]:
        return [
            MailingList.from_row(row) for row in self.store.find("lists", account_id=account_id)
        ]

    def update(self, list_id: str, **changes) -> MailingList:
        mailing_list = self.get(list_id)
        for name, value in changes.items():
            if name not in ("name", "double_opt_in", "from_name", "from_email"):
                raise Invalid(f"A list has no setting {name!r}.")
            if value is not None:
                setattr(mailing_list, name, value)
        self.store.put("lists", mailing_list.to_row())
        return mailing_list

    def copy_subscribers(
        self, source_id: str, target_id: str, members: list[Subscriber]
    ) -> list[Subscriber]:
        """Put copies of `members` (active subscribers of the source) on the target list.

        Addresses the target already has, in any status, are left alone. The copies are
        active straight away: they confirmed on the source list. They count against the
        account's subscriber limit, all or nothing.
        """
        source = self.get(source_id)
        target = self.get(target_id)
        if source.account_id != target.account_id:
            raise Invalid("Subscribers can only be copied between lists of one account.")
        if source.id == target.id:
            raise Invalid("A list can't be copied onto itself.")
        now = self.clock()
        copied = []
        wanted = []
        for member in members:
            if self.index.on_list(target.id, member.email):
                continue
            if any(emails.key(member.email) == emails.key(other.email) for other in wanted):
                continue
            wanted.append(member)
        with self.quotas.adding_subscribers(target.account_id, len(wanted)):
            copied = self._copy(target, wanted, now)
        self.emit(
            "list.copied",
            target.account_id,
            {"source": source.id, "target": target.id, "copied": [s.id for s in copied]},
        )
        return copied

    def _copy(self, target: MailingList, members: list[Subscriber], now: str) -> list[Subscriber]:
        copied = []
        for member in members:
            copy = Subscriber(
                id=ids.next_id(self.store, "subscribers"),
                account_id=target.account_id,
                list_id=target.id,
                email=member.email,
                name=member.name,
                fields=dict(member.fields),
                tags=list(member.tags),
                status="active",
                source="copy",
                created_at=now,
                confirmed_at=now,
            )
            self.store.put("subscribers", copy.to_row())
            copied.append(copy)
        return copied
