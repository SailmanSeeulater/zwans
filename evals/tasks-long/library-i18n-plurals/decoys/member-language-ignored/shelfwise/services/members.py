"""Members and their cards.

Each member has a name, a card number (6 to 14 digits, unique), an email address for
notices, a home branch, a preferred language for notices (or none: the library's
default), and possibly a block: a date until which they can't borrow or
place holds. Commands take a member by id ("m3") or by card number. A member who leaves
keeps their history but can't borrow again; they must have returned everything first.
"""

from datetime import date

from shelfwise import ids
from shelfwise.errors import InvalidValue, NotFound, PolicyError, StateError
from shelfwise.i18n import check_language
from shelfwise.models import Member
from shelfwise.services.base import Service
from shelfwise.text import card_ok, clean_card


def _check_email(email: str) -> str:
    email = (email or "").strip()
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        raise InvalidValue("error.bad_email", email=email)
    return email


def _check_language(language: str | None) -> str | None:
    """None or "" means no preference; anything else must be a language shelfwise speaks."""
    if not language:
        return None
    return check_language(language)


class MemberService(Service):
    def __init__(self, ctx, branches) -> None:
        super().__init__(ctx)
        self.branches = branches

    def register(
        self,
        name: str,
        card: str,
        email: str = "",
        branch: str | None = None,
        language: str | None = None,
    ) -> Member:
        if not name.strip():
            raise InvalidValue("error.member_needs_name")
        card = clean_card(card)
        if not card_ok(card):
            raise InvalidValue("error.bad_card", card=card)
        if self.find_card(card) is not None:
            raise InvalidValue("error.card_taken", card=card)
        branch_id = self.branches.get(branch).id if branch else ""
        language = _check_language(language)
        member = Member(
            id=ids.next_id(self.store, "members"),
            name=name.strip(),
            card=card,
            email=_check_email(email),
            branch_id=branch_id,
            joined_on=self.today(),
            language=language,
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
            raise NotFound("error.no_member", ref=ref)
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
                    raise InvalidValue("error.member_needs_name")
                row["name"] = value.strip()
            elif key == "email":
                row["email"] = _check_email(value)
            elif key == "branch":
                row["branch_id"] = self.branches.get(value).id if value else ""
            elif key == "language":
                row["language"] = _check_language(value)
            else:
                raise InvalidValue("error.no_member_field", field=key)
        updated = Member.from_row(row)
        self.save(updated)
        return updated

    def require_active(self, ref: str) -> Member:
        member = self.get(ref)
        if not member.active:
            raise StateError("error.member_left", name=member.name)
        return member

    def require_unblocked(self, member: Member) -> None:
        if member.blocked_on(self.today()):
            raise PolicyError(
                "error.card_blocked", card=member.card, until=member.blocked_until
            )

    def leave(self, ref: str, open_loans: int) -> Member:
        member = self.require_active(ref)
        if open_loans:
            raise StateError("error.still_has_loans", name=member.name, count=open_loans)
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
            raise StateError("error.not_blocked", name=member.name)
        row = member.to_row()
        row["blocked_until"] = None
        updated = Member.from_row(row)
        self.save(updated)
        return updated
