"""Members and their cards.

Each member has a name, a card number (6 to 14 digits, unique), an email address for
notices, a home branch, and possibly a block: a date until which they can't borrow or
place holds. Commands take a member by id ("m3") or by card number. A member who leaves
keeps their history but can't borrow again; they must have returned everything first.
"""

from datetime import date

from shelfwise import ids
from shelfwise.errors import InvalidValue, NotFound, PolicyError, StateError
from shelfwise.models import Member
from shelfwise.services.base import Service
from shelfwise.text import card_ok, clean_card


def _check_email(email: str) -> str:
    email = (email or "").strip()
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        raise InvalidValue(f"'{email}' is not an email address.")
    return email


class MemberService(Service):
    def __init__(self, ctx, branches) -> None:
        super().__init__(ctx)
        self.branches = branches

    def register(
        self, name: str, card: str, email: str = "", branch: str | None = None
    ) -> Member:
        if not name.strip():
            raise InvalidValue("A member needs a name.")
        card = clean_card(card)
        if not card_ok(card):
            raise InvalidValue(f"'{card}' is not a card number (6 to 14 digits).")
        if self.find_card(card) is not None:
            raise InvalidValue(f"Card {card} already belongs to someone.")
        branch_id = self.branches.get(branch).id if branch else ""
        member = Member(
            id=ids.next_id(self.store, "members"),
            name=name.strip(),
            card=card,
            email=_check_email(email),
            branch_id=branch_id,
            joined_on=self.today(),
        )
        self.store.put("members", member.to_row())
        self.bus.publish("member.created", member.id)
        return member

    def find_card(self, card: str) -> Member | None:
        card = clean_card(card)
        for row in self.store.rows("members"):
            if row["card"] == card:
                return Member.from_row(row)
        return None

    def get(self, ref: str) -> Member:
        row = self.store.get("members", ref)
        if row is not None:
            return Member.from_row(row)
        member = self.find_card(ref)
        if member is None:
            raise NotFound(f"No member '{ref}'.")
        return member

    def all(self, include_left: bool = False) -> list[Member]:
        members = [Member.from_row(row) for row in self.store.rows("members")]
        return [m for m in members if include_left or m.active]

    def save(self, member: Member) -> None:
        self.store.put("members", member.to_row())
        self.bus.publish("member.updated", member.id)

    def update(self, ref: str, **changes) -> Member:
        member = self.get(ref)
        row = member.to_row()
        for key, value in changes.items():
            if value is None:
                continue
            if key == "name":
                if not value.strip():
                    raise InvalidValue("A member needs a name.")
                row["name"] = value.strip()
            elif key == "email":
                row["email"] = _check_email(value)
            elif key == "branch":
                row["branch_id"] = self.branches.get(value).id if value else ""
            else:
                raise InvalidValue(f"Members have no field '{key}'.")
        updated = Member.from_row(row)
        self.save(updated)
        return updated

    def require_active(self, ref: str) -> Member:
        member = self.get(ref)
        if not member.active:
            raise StateError(f"{member.name} has left the library.")
        return member

    def require_unblocked(self, member: Member) -> None:
        if member.blocked_on(self.today()):
            raise PolicyError(f"Card {member.card} is blocked until {member.blocked_until}.")

    def leave(self, ref: str, open_loans: int) -> Member:
        member = self.require_active(ref)
        if open_loans:
            raise StateError(f"{member.name} still has {open_loans} loans out.")
        row = member.to_row()
        row["status"] = "left"
        updated = Member.from_row(row)
        self.save(updated)
        return updated

    def block(self, member: Member, until: date, title_id: str, days_late: int) -> Member:
        """Block the card until `until`, unless it's already blocked as long or longer."""
        if member.blocked_until is not None and member.blocked_until >= until:
            return member
        row = member.to_row()
        row["blocked_until"] = until.isoformat()
        updated = Member.from_row(row)
        self.store.put("members", row)
        self.bus.publish(
            "member.blocked", member.id, until=until, title_id=title_id, days_late=days_late
        )
        return updated

    def unblock(self, ref: str) -> Member:
        member = self.get(ref)
        if not member.blocked_on(self.today()):
            raise StateError(f"{member.name}'s card isn't blocked.")
        row = member.to_row()
        row["blocked_until"] = None
        updated = Member.from_row(row)
        self.save(updated)
        return updated
