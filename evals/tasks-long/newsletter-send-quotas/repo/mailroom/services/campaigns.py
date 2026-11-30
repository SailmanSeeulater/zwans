"""Campaigns: one email to a list (or a segment of it), drafted, scheduled, then sent.

A campaign goes to the list's active subscribers who are in its segment, if it has one,
in subscriber id order. Sending is the sender's job (services/sender.py); this module
keeps the campaign records.
"""

from mailroom import clock as clocks
from mailroom import ids
from mailroom.errors import Invalid, NotFound
from mailroom.models import Campaign, Subscriber
from mailroom.services.base import Service
from mailroom.services.segments import matches


class CampaignService(Service):
    def __init__(self, *args, lists, segments, templates) -> None:
        super().__init__(*args)
        self.lists = lists
        self.segments = segments
        self.templates = templates

    def create(
        self,
        list_id: str,
        subject: str | None = None,
        body: str | None = None,
        template_id: str | None = None,
        segment_id: str | None = None,
    ) -> Campaign:
        mailing_list = self.lists.get(list_id)
        if template_id is not None:
            template = self.templates.get(template_id)
            subject = template.subject if subject is None else subject
            body = template.body if body is None else body
        if not subject or not subject.strip():
            raise Invalid("A campaign needs a subject.")
        if segment_id is not None and self.segments.get(segment_id).list_id != list_id:
            raise Invalid(f"Segment {segment_id} belongs to another list.")
        campaign = Campaign(
            id=ids.next_id(self.store, "campaigns"),
            account_id=mailing_list.account_id,
            list_id=list_id,
            subject=subject,
            body=body or "",
            segment_id=segment_id,
            template_id=template_id,
            created_at=self.clock(),
        )
        self.store.put("campaigns", campaign.to_row())
        return campaign

    def get(self, campaign_id: str) -> Campaign:
        row = self.store.get("campaigns", campaign_id)
        if row is None:
            raise NotFound("campaign", campaign_id)
        return Campaign.from_row(row)

    def for_account(self, account_id: str, status: str | None = None) -> list[Campaign]:
        return [
            Campaign.from_row(row)
            for row in self.store.find("campaigns", account_id=account_id)
            if status is None or row["status"] == status
        ]

    def save(self, campaign: Campaign) -> None:
        self.store.put("campaigns", campaign.to_row())

    def update(
        self,
        campaign_id: str,
        subject: str | None = None,
        body: str | None = None,
        segment_id: str | None = None,
    ) -> Campaign:
        campaign = self.get(campaign_id)
        if campaign.status not in ("draft", "scheduled"):
            raise Invalid(f"Campaign {campaign.id} is {campaign.status}; it can't change.")
        if subject is not None:
            campaign.subject = subject
        if body is not None:
            campaign.body = body
        if segment_id is not None:
            if self.segments.get(segment_id).list_id != campaign.list_id:
                raise Invalid(f"Segment {segment_id} belongs to another list.")
            campaign.segment_id = segment_id
        self.save(campaign)
        return campaign

    def schedule(self, campaign_id: str, at: str) -> Campaign:
        campaign = self.get(campaign_id)
        if campaign.status not in ("draft", "scheduled"):
            raise Invalid(f"Campaign {campaign.id} is {campaign.status}; it can't be scheduled.")
        try:
            campaign.scheduled_at = clocks.normalize(at)
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        campaign.status = "scheduled"
        self.save(campaign)
        return campaign

    def unschedule(self, campaign_id: str) -> Campaign:
        campaign = self.get(campaign_id)
        if campaign.status != "scheduled":
            raise Invalid(f"Campaign {campaign.id} is not scheduled.")
        campaign.status = "draft"
        campaign.scheduled_at = None
        self.save(campaign)
        return campaign

    def cancel(self, campaign_id: str) -> Campaign:
        campaign = self.get(campaign_id)
        if campaign.status not in ("draft", "scheduled"):
            raise Invalid(f"Campaign {campaign.id} is {campaign.status}; it can't be cancelled.")
        campaign.status = "cancelled"
        self.save(campaign)
        return campaign

    def duplicate(self, campaign_id: str) -> Campaign:
        original = self.get(campaign_id)
        return self.create(
            original.list_id,
            subject=original.subject,
            body=original.body,
            segment_id=original.segment_id,
        )

    def audience(self, campaign: Campaign) -> list[Subscriber]:
        """Everyone the campaign would go to right now."""
        rows = self.store.find("subscribers", list_id=campaign.list_id, status="active")
        members = [Subscriber.from_row(row) for row in rows]
        if campaign.segment_id is None:
            return members
        segment = self.segments.get(campaign.segment_id)
        return [member for member in members if matches(member, segment)]

    def due(self, now: str) -> list[Campaign]:
        scheduled = [
            Campaign.from_row(row)
            for row in self.store.find("campaigns", status="scheduled")
            if row["scheduled_at"] and row["scheduled_at"] <= now
        ]
        return sorted(scheduled, key=lambda c: (c.scheduled_at, ids.sort_key(c.id)))
