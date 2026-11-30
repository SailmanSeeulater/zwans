"""The notice queue.

Notices are written when something happens that a member should hear about, and wait in
the `notices` table until `shelfwise deliver` sends them. Welcome, hold-ready, blocked
and hold-expired notices follow events on the bus; due-soon and overdue notices are
written by the daily run.

Each notice is written in the member's language, or the library's default language if
they have none, as they are when the notice is written, and keeps that text.
"""

from datetime import date

from shelfwise import ids
from shelfwise.errors import NotFound
from shelfwise.events import Event
from shelfwise.models import Member, Notice
from shelfwise.notices.templates import render
from shelfwise.services.base import Service


class NoticeService(Service):
    def __init__(self, ctx, members, catalogue, branches) -> None:
        super().__init__(ctx)
        self.members = members
        self.catalogue = catalogue
        self.branches = branches

    def attach(self) -> None:
        self.bus.subscribe("member.created", self._welcome)
        self.bus.subscribe("hold.ready", self._hold_ready)
        self.bus.subscribe("hold.expired", self._hold_expired)
        self.bus.subscribe("member.blocked", self._blocked)

    # -- writing notices --------------------------------------------------------------

    def queue(self, member: Member, kind: str, items: list[dict] | None = None, **params) -> Notice:
        language = self.ctx.language_for(member)
        subject, body = render(
            kind, language, member.name, self.ctx.library_name, items=items, **params
        )
        notice = Notice(
            id=ids.next_id(self.store, "notices"),
            member_id=member.id,
            kind=kind,
            subject=subject,
            body=body,
            created_on=self.today(),
            language=language,
        )
        self.store.put("notices", notice.to_row())
        self.bus.publish("notice.queued", notice.id, member_id=member.id, kind=kind)
        return notice

    def _welcome(self, event: Event) -> None:
        member = self.members.get(event.record_id)
        self.queue(member, "welcome", card=member.card, count=self.ctx.policy.max_loans)

    def _hold_ready(self, event: Event) -> None:
        hold = event.data
        row = self.store.get("holds", event.record_id)
        member = self.members.get(hold["member_id"])
        title = self.catalogue.title(hold["title_id"])
        branch = self.branches.get(row["pickup_branch"])
        until = date.fromisoformat(row["ready_until"])
        self.queue(member, "hold_ready", title=title.title, branch=branch.name, until=until)

    def _hold_expired(self, event: Event) -> None:
        row = self.store.get("holds", event.record_id)
        member = self.members.get(row["member_id"])
        title = self.catalogue.title(row["title_id"])
        until = date.fromisoformat(row["ready_until"])
        self.queue(member, "hold_expired", title=title.title, until=until)

    def _blocked(self, event: Event) -> None:
        member = self.members.get(event.record_id)
        title = self.catalogue.title(event.data["title_id"])
        self.queue(
            member,
            "blocked",
            title=title.title,
            count=event.data["days_late"],
            until=event.data["until"],
        )

    # -- reading them -----------------------------------------------------------------

    def get(self, notice_id: str) -> Notice:
        row = self.store.get("notices", notice_id)
        if row is None:
            raise NotFound("error.no_notice", id=notice_id)
        return Notice.from_row(row)

    def all(self, member_id: str | None = None, unsent_only: bool = False) -> list[Notice]:
        notices = [Notice.from_row(row) for row in self.store.rows("notices")]
        if member_id is not None:
            notices = [n for n in notices if n.member_id == member_id]
        if unsent_only:
            notices = [n for n in notices if n.sent_on is None]
        return notices

    def mark_sent(self, notice: Notice, day: date) -> None:
        row = notice.to_row()
        row["sent_on"] = day.isoformat()
        self.store.put("notices", row)
