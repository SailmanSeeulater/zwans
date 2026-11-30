"""The address index: which subscribers have a given email address.

Built from the subscribers table when mailroom opens and kept current by watching the
store, so undo, rollbacks and restores are seen like any other change. Addresses are
compared ignoring case.
"""

from collections import defaultdict

from mailroom import emails
from mailroom.store import Store


class AddressIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._by_list: dict[tuple[str, str], str] = {}
        self._by_account: dict[tuple[str, str], set[str]] = defaultdict(set)

    def attach(self) -> None:
        self.store.watch(self._changed)

    def rebuild(self) -> None:
        self._by_list = {}
        self._by_account = defaultdict(set)
        for row in self.store.rows("subscribers"):
            self._add(row)

    def _add(self, row: dict) -> None:
        address = emails.key(row["email"])
        self._by_list[(row["list_id"], address)] = row["id"]
        self._by_account[(row["account_id"], address)].add(row["id"])

    def _remove(self, row: dict) -> None:
        address = emails.key(row["email"])
        if self._by_list.get((row["list_id"], address)) == row["id"]:
            del self._by_list[(row["list_id"], address)]
        self._by_account[(row["account_id"], address)].discard(row["id"])

    def _changed(self, table: str, key: str, before: dict | None, after: dict | None) -> None:
        if table != "subscribers":
            return
        if before is not None:
            self._remove(before)
        if after is not None:
            self._add(after)

    def on_list(self, list_id: str, address: str) -> str | None:
        return self._by_list.get((list_id, emails.key(address)))

    def in_account(self, account_id: str, address: str) -> list[str]:
        return sorted(self._by_account.get((account_id, emails.key(address)), ()))
