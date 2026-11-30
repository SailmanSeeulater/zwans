"""Accounts, their plans and their API keys."""

from mailroom import emails, ids, tokens
from mailroom.errors import Invalid, NotFound
from mailroom.models import Account, ApiKey
from mailroom.plans import DEFAULT_PLAN, check_limit, check_plan, effective_limits
from mailroom.services.base import Service


class AccountService(Service):
    def create(self, name: str, plan: str = DEFAULT_PLAN, owner_email: str = "") -> Account:
        name = name.strip()
        if not name:
            raise Invalid("An account needs a name.")
        if owner_email:
            owner_email = emails.check(owner_email)
        account = Account(
            id=ids.next_id(self.store, "accounts"),
            name=name,
            plan=check_plan(plan),
            owner_email=owner_email,
            created_at=self.clock(),
        )
        self.store.put("accounts", account.to_row())
        self.emit("account.created", account.id, account.to_row())
        return account

    def get(self, account_id: str) -> Account:
        row = self.store.get("accounts", account_id)
        if row is None:
            raise NotFound("account", account_id)
        return Account.from_row(row)

    def all(self) -> list[Account]:
        return [Account.from_row(row) for row in self.store.rows("accounts")]

    def default_id(self) -> str:
        keys = self.store.keys("accounts")
        if not keys:
            raise Invalid("There are no accounts yet; add one with `mailroom account add`.")
        return keys[0]

    def rename(self, account_id: str, name: str) -> Account:
        account = self.get(account_id)
        if not name.strip():
            raise Invalid("An account needs a name.")
        account.name = name.strip()
        self.store.put("accounts", account.to_row())
        return account

    def change_plan(self, account_id: str, plan: str) -> Account:
        account = self.get(account_id)
        account.plan = check_plan(plan)
        self.store.put("accounts", account.to_row())
        self.emit("account.plan_changed", account.id, account.to_row())
        return account

    def limits(self, account_id: str) -> dict[str, int | None]:
        account = self.get(account_id)
        return effective_limits(account.plan, account.limits)

    def set_limit(self, account_id: str, name: str, value: int | None) -> Account:
        """Override one limit for this account; None goes back to the plan's."""
        account = self.get(account_id)
        value = check_limit(name, value)
        if value is None:
            account.limits.pop(name, None)
        else:
            account.limits[name] = value
        self.store.put("accounts", account.to_row())
        return account

    # -- API keys ---------------------------------------------------------------------

    def create_key(self, account_id: str, label: str = "") -> ApiKey:
        self.get(account_id)
        key_id = ids.next_id(self.store, "keys")
        key = ApiKey(
            id=key_id,
            account_id=account_id,
            token=tokens.api_token(self.settings.secret, key_id, account_id),
            label=label,
            created_at=self.clock(),
        )
        self.store.put("keys", key.to_row())
        return key

    def keys(self, account_id: str) -> list[ApiKey]:
        return [ApiKey.from_row(row) for row in self.store.find("keys", account_id=account_id)]

    def revoke_key(self, key_id: str) -> ApiKey:
        row = self.store.get("keys", key_id)
        if row is None:
            raise NotFound("key", key_id)
        key = ApiKey.from_row(row)
        key.revoked = True
        self.store.put("keys", key.to_row())
        return key

    def key_for_token(self, token: str) -> ApiKey | None:
        for row in self.store.rows("keys"):
            if not row.get("revoked") and tokens.same(row["token"], token):
                return ApiKey.from_row(row)
        return None
