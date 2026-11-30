"""`Mailroom`: the one object the CLI, the API, the form, the importer and the jobs go through.

It owns the store, the event bus, the address index and the services, wires them
together, and runs every change as one undoable operation.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mailroom.clock import Clock, system_clock
from mailroom.config import Settings, load_settings
from mailroom.errors import Invalid
from mailroom.events import Bus
from mailroom.index import AddressIndex
from mailroom.models import (
    Account,
    ApiKey,
    Autoresponder,
    Campaign,
    MailingList,
    Message,
    Notice,
    Segment,
    Subscriber,
    Template,
)
from mailroom.services.accounts import AccountService
from mailroom.services.autoresponders import AutoresponderService
from mailroom.services.bounces import BounceService
from mailroom.services.campaigns import CampaignService
from mailroom.services.lists import ListService
from mailroom.services.notices import NoticeService
from mailroom.services.quotas import QuotaService
from mailroom.services.segments import SegmentService
from mailroom.services.sender import Sender
from mailroom.services.subscribers import SubscriberService
from mailroom.services.templates import TemplateService
from mailroom.services.undo import UndoLog
from mailroom.store import Store


class Mailroom:
    def __init__(
        self, store: Store, clock: Clock = system_clock, settings: Settings | None = None
    ) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings or Settings()
        self.bus = Bus()
        self.undo_log = UndoLog(store, clock, self.settings.undo_limit)
        self.index = AddressIndex(store)

        args = (store, self.bus, clock, self.settings)
        self.accounts = AccountService(*args)
        self.notices = NoticeService(*args)
        self.quotas = QuotaService(*args, accounts=self.accounts, notices=self.notices)
        self.lists = ListService(
            *args, accounts=self.accounts, index=self.index, quotas=self.quotas
        )
        self.segments = SegmentService(*args, lists=self.lists)
        self.templates = TemplateService(*args, accounts=self.accounts)
        self.campaigns = CampaignService(
            *args, lists=self.lists, segments=self.segments, templates=self.templates
        )
        self.sender = Sender(
            *args,
            lists=self.lists,
            campaigns=self.campaigns,
            notices=self.notices,
            quotas=self.quotas,
        )
        self.subscribers = SubscriberService(
            *args, lists=self.lists, index=self.index, sender=self.sender, quotas=self.quotas
        )
        self.autoresponders = AutoresponderService(
            *args,
            lists=self.lists,
            templates=self.templates,
            sender=self.sender,
            quotas=self.quotas,
        )
        self.bounces = BounceService(*args, index=self.index, notices=self.notices)

        self.index.attach()
        self.autoresponders.attach()
        self.rebuild_indexes()

    @classmethod
    def memory(cls, clock: Clock = system_clock, settings: Settings | None = None) -> "Mailroom":
        return cls(Store.memory(), clock, settings)

    @classmethod
    def open(
        cls, path: str | Path, clock: Clock = system_clock, settings: Settings | None = None
    ) -> "Mailroom":
        path = Path(path)
        if settings is None:
            settings = load_settings(path.with_name("mailroom.toml"))
        return cls(Store.open(path), clock, settings)

    def save(self) -> Path:
        return self.store.save()

    def rebuild_indexes(self) -> None:
        self.index.rebuild()

    @contextmanager
    def operation(self, label: str) -> Iterator[None]:
        """Run a group of changes as one undo step; if anything fails, none of it sticks."""
        with self.undo_log.operation(label):
            yield

    # -- accounts ---------------------------------------------------------------------

    def add_account(self, name: str, plan: str = "free", owner_email: str = "") -> Account:
        with self.operation("add account"):
            return self.accounts.create(name, plan, owner_email)

    def account(self, account_id: str) -> Account:
        return self.accounts.get(account_id)

    def change_plan(self, account_id: str, plan: str) -> Account:
        with self.operation("change plan"):
            return self.accounts.change_plan(account_id, plan)

    def limits(self, account_id: str) -> dict[str, int | None]:
        return self.accounts.limits(account_id)

    def set_limit(self, account_id: str, name: str, value: int | None) -> Account:
        with self.operation("set limit"):
            return self.accounts.set_limit(account_id, name, value)

    def usage(self, account_id: str) -> dict:
        return self.quotas.usage(account_id)

    def add_key(self, account_id: str, label: str = "") -> ApiKey:
        with self.operation("add key"):
            return self.accounts.create_key(account_id, label)

    def revoke_key(self, key_id: str) -> ApiKey:
        with self.operation("revoke key"):
            return self.accounts.revoke_key(key_id)

    # -- lists ------------------------------------------------------------------------

    def add_list(self, account_id: str, name: str, **settings) -> MailingList:
        with self.operation("add list"):
            return self.lists.create(account_id, name, **settings)

    def mailing_list(self, list_id: str) -> MailingList:
        return self.lists.get(list_id)

    def lists_of(self, account_id: str) -> list[MailingList]:
        return self.lists.for_account(account_id)

    def update_list(self, list_id: str, **changes) -> MailingList:
        with self.operation("update list"):
            return self.lists.update(list_id, **changes)

    def copy_subscribers(
        self, source_id: str, target_id: str, segment_id: str | None = None
    ) -> list[Subscriber]:
        with self.operation("copy subscribers"):
            if segment_id is not None:
                if self.segments.get(segment_id).list_id != source_id:
                    raise Invalid(f"Segment {segment_id} belongs to another list.")
                members = self.segments.members(segment_id)
            else:
                members = self.subscribers.for_list(source_id, status="active")
            return self.lists.copy_subscribers(source_id, target_id, members)

    # -- subscribers ------------------------------------------------------------------

    def subscribe(self, list_id: str, email: str, **details) -> Subscriber:
        with self.operation("add subscriber"):
            return self.subscribers.add(list_id, email, **details)

    def subscribe_many(
        self, list_id: str, entries: list[dict], source: str = "api"
    ) -> list[Subscriber]:
        with self.operation("add subscribers"):
            return self.subscribers.add_many(list_id, entries, source)

    def subscriber(self, subscriber_id: str) -> Subscriber:
        return self.subscribers.get(subscriber_id)

    def subscribers_of(self, list_id: str, status: str | None = None) -> list[Subscriber]:
        return self.subscribers.for_list(list_id, status)

    def update_subscriber(self, subscriber_id: str, **changes) -> Subscriber:
        with self.operation("update subscriber"):
            return self.subscribers.update(subscriber_id, **changes)

    def tag(self, subscriber_id: str, *tags: str) -> Subscriber:
        with self.operation("tag"):
            return self.subscribers.tag(subscriber_id, list(tags))

    def untag(self, subscriber_id: str, *tags: str) -> Subscriber:
        with self.operation("untag"):
            return self.subscribers.tag(subscriber_id, list(tags), remove=True)

    def confirm(self, subscriber_id: str) -> Subscriber:
        with self.operation("confirm"):
            return self.subscribers.confirm(subscriber_id)

    def confirm_link(self, token: str) -> Subscriber:
        subscriber = self.subscribers.by_token(token, "confirm")
        return self.confirm(subscriber.id)

    def unsubscribe(self, subscriber_id: str) -> Subscriber:
        with self.operation("unsubscribe"):
            return self.subscribers.unsubscribe(subscriber_id)

    def unsubscribe_link(self, token: str) -> Subscriber:
        subscriber = self.subscribers.by_token(token, "unsubscribe")
        return self.unsubscribe(subscriber.id)

    def resubscribe(self, subscriber_id: str) -> Subscriber:
        with self.operation("resubscribe"):
            return self.subscribers.resubscribe(subscriber_id)

    def delete_subscriber(self, subscriber_id: str) -> Subscriber:
        with self.operation("delete subscriber"):
            return self.subscribers.delete(subscriber_id)

    def find_subscribers(self, account_id: str, email: str) -> list[Subscriber]:
        return [self.subscribers.get(key) for key in self.index.in_account(account_id, email)]

    # -- segments and templates -------------------------------------------------------

    def add_segment(self, list_id: str, name: str, rules: list[str], match: str = "all"):
        with self.operation("add segment"):
            return self.segments.create(list_id, name, rules, match)

    def segment(self, segment_id: str) -> Segment:
        return self.segments.get(segment_id)

    def segment_members(self, segment_id: str) -> list[Subscriber]:
        return self.segments.members(segment_id)

    def add_template(self, account_id: str, name: str, subject: str, body: str) -> Template:
        with self.operation("add template"):
            return self.templates.create(account_id, name, subject, body)

    def template(self, template_id: str) -> Template:
        return self.templates.get(template_id)

    # -- campaigns --------------------------------------------------------------------

    def add_campaign(self, list_id: str, **details) -> Campaign:
        with self.operation("add campaign"):
            return self.campaigns.create(list_id, **details)

    def campaign(self, campaign_id: str) -> Campaign:
        return self.campaigns.get(campaign_id)

    def campaigns_of(self, account_id: str, status: str | None = None) -> list[Campaign]:
        return self.campaigns.for_account(account_id, status)

    def update_campaign(self, campaign_id: str, **changes) -> Campaign:
        with self.operation("update campaign"):
            return self.campaigns.update(campaign_id, **changes)

    def schedule(self, campaign_id: str, at: str) -> Campaign:
        with self.operation("schedule campaign"):
            return self.campaigns.schedule(campaign_id, at)

    def unschedule(self, campaign_id: str) -> Campaign:
        with self.operation("unschedule campaign"):
            return self.campaigns.unschedule(campaign_id)

    def cancel(self, campaign_id: str) -> Campaign:
        with self.operation("cancel campaign"):
            return self.campaigns.cancel(campaign_id)

    def send(self, campaign_id: str) -> Campaign:
        with self.operation("send campaign"):
            audience = self.campaigns.audience(self.campaigns.get(campaign_id))
            account_id = self.campaigns.get(campaign_id).account_id
            with self.quotas.sending(account_id, len(audience), self.clock()[:7]):
                return self.sender.send_campaign(campaign_id)

    def send_test(self, campaign_id: str, addresses: list[str]) -> list[Message]:
        with self.operation("send test"):
            return self.sender.send_test(campaign_id, addresses)

    def resend(self, campaign_id: str) -> list[Message]:
        with self.operation("resend campaign"):
            return self.sender.resend(campaign_id)

    def audience(self, campaign_id: str) -> list[Subscriber]:
        return self.campaigns.audience(self.campaigns.get(campaign_id))

    # -- autoresponders, bounces, notices ---------------------------------------------

    def add_autoresponder(
        self, list_id: str, template_id: str, delay_minutes: int = 0
    ) -> Autoresponder:
        with self.operation("add autoresponder"):
            return self.autoresponders.create(list_id, template_id, delay_minutes)

    def bounce(self, address: str, hard: bool = True, account_id: str | None = None):
        with self.operation("bounce"):
            return self.bounces.record(address, hard=hard, account_id=account_id)

    def notices_of(self, account_id: str, kind: str | None = None) -> list[Notice]:
        return self.notices.for_account(account_id, kind)

    def outbox(self, account_id: str | None = None, status: str | None = None) -> list[Message]:
        from mailroom.jobs.delivery import outbox

        return outbox(self, account_id, status)

    # -- undo -------------------------------------------------------------------------

    def undo(self) -> str:
        label = self.undo_log.undo()
        self.rebuild_indexes()
        return label

    def history(self) -> list[dict]:
        return self.undo_log.history()
