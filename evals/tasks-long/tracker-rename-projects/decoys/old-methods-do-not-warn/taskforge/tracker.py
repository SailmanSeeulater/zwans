"""`Tracker`: the one object the CLI, the importer, the jobs and the tests go through.

It owns the store, the event bus, the in-memory indexes and the services, wires them
together, and runs every change as one undoable operation.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from taskforge.clock import Clock, system_clock
from taskforge.compat import renamed_keyword


def renamed_function(func, old):
    return func
from taskforge.config import Settings, load_settings
from taskforge.events import Bus
from taskforge.index import LabelIndex, SearchIndex
from taskforge.models import (
    Comment,
    Issue,
    Mail,
    Milestone,
    OutboxMessage,
    Workspace,
    SavedFilter,
    Subscription,
)
from taskforge.notify.mailer import Mailer
from taskforge.services.comments import CommentService
from taskforge.services.filters import FilterService
from taskforge.services.finder import Finder
from taskforge.services.issues import IssueService
from taskforge.services.milestones import MilestoneService
from taskforge.services.projects import WorkspaceService
from taskforge.services.undo import UndoLog
from taskforge.services.webhooks import WebhookService
from taskforge.store import Store


class Tracker:
    def __init__(
        self, store: Store, clock: Clock = system_clock, settings: Settings | None = None
    ) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings or Settings()
        self.bus = Bus()
        self.undo_log = UndoLog(store, clock, self.settings.undo_limit)

        self.search_index = SearchIndex(store)
        self.label_index = LabelIndex(store)

        args = (store, self.bus, clock, self.settings)
        self.workspaces_service = WorkspaceService(*args)
        self.issues = IssueService(*args, workspaces=self.workspaces_service)
        self.comments_service = CommentService(*args, issues=self.issues)
        self.milestones_service = MilestoneService(*args, workspaces=self.workspaces_service)
        self.filters = FilterService(*args)
        self.webhooks = WebhookService(*args, workspaces=self.workspaces_service)
        self.mailer = Mailer(store, clock, self.settings)
        self.finder = Finder(store, self.search_index)

        self.search_index.attach(self.bus)
        self.label_index.attach(self.bus)
        self.webhooks.attach()
        self.mailer.attach(self.bus)
        self.rebuild_indexes()

    @classmethod
    def memory(cls, clock: Clock = system_clock, settings: Settings | None = None) -> "Tracker":
        return cls(Store.memory(), clock, settings)

    @classmethod
    def open(
        cls, path: str | Path, clock: Clock = system_clock, settings: Settings | None = None
    ) -> "Tracker":
        path = Path(path)
        if settings is None:
            settings = load_settings(path.with_name("taskforge.toml"))
        return cls(Store.open(path), clock, settings)

    def save(self) -> Path:
        return self.store.save()

    def rebuild_indexes(self) -> None:
        self.search_index.rebuild()
        self.label_index.rebuild()

    @contextmanager
    def operation(self, label: str) -> Iterator[None]:
        """Run a group of changes as one undo step; if anything fails, none of it sticks."""
        try:
            with self.undo_log.operation(label):
                yield
        except Exception:
            if not self.undo_log.busy:
                self.rebuild_indexes()
            raise

    # -- workspaces ---------------------------------------------------------------------

    def add_workspace(self, key: str, name: str, description: str = "", lead: str = "") -> Workspace:
        with self.operation("add workspace"):
            return self.workspaces_service.create(key, name, description, lead)

    def workspace(self, key: str) -> Workspace:
        return self.workspaces_service.get(key)

    def workspaces(self, include_archived: bool = False) -> list[Workspace]:
        return self.workspaces_service.all(include_archived)

    def update_workspace(self, key: str, **changes) -> Workspace:
        with self.operation("update workspace"):
            return self.workspaces_service.update(key, **changes)

    def archive_workspace(self, key: str) -> Workspace:
        with self.operation("archive workspace"):
            return self.workspaces_service.set_archived(key, True)

    def unarchive_workspace(self, key: str) -> Workspace:
        with self.operation("unarchive workspace"):
            return self.workspaces_service.set_archived(key, False)

    def export_workspace(self, key: str) -> dict:
        from taskforge.io.json_export import export_workspace

        return export_workspace(self, key)

    # The 2.x names of the workspace methods.
    add_project = renamed_function(add_workspace, "Tracker.add_project")
    project = renamed_function(workspace, "Tracker.project")
    projects = renamed_function(workspaces, "Tracker.projects")
    update_project = renamed_function(update_workspace, "Tracker.update_project")
    archive_project = renamed_function(archive_workspace, "Tracker.archive_project")
    unarchive_project = renamed_function(unarchive_workspace, "Tracker.unarchive_project")
    export_project = renamed_function(export_workspace, "Tracker.export_project")

    # -- issues -----------------------------------------------------------------------

    @renamed_keyword()
    def add_issue(self, workspace: str, title: str, **details) -> Issue:
        with self.operation("add issue"):
            return self.issues.create(workspace, title, **details)

    def issue(self, issue_id: str) -> Issue:
        return self.issues.get(issue_id)

    @renamed_keyword()
    def list_issues(
        self,
        workspace: str | None = None,
        status: str | None = None,
        assignee: str | None = None,
        open_only: bool = False,
    ) -> list[Issue]:
        return self.issues.all(workspace, status, assignee, open_only)

    def update_issue(self, issue_id: str, **changes) -> Issue:
        with self.operation("update issue"):
            return self.issues.update(issue_id, **changes)

    def assign(self, issue_id: str, assignee: str | None) -> Issue:
        with self.operation("assign"):
            return self.issues.assign(issue_id, assignee)

    def transition(self, issue_id: str, status: str) -> Issue:
        with self.operation("transition"):
            return self.issues.transition(issue_id, status)

    def label(self, issue_id: str, *labels: str) -> Issue:
        with self.operation("label"):
            return self.issues.label(issue_id, *labels)

    def unlabel(self, issue_id: str, *labels: str) -> Issue:
        with self.operation("unlabel"):
            return self.issues.unlabel(issue_id, *labels)

    def watch(self, issue_id: str, person: str) -> Issue:
        with self.operation("watch"):
            return self.issues.watch(issue_id, person)

    def unwatch(self, issue_id: str, person: str) -> Issue:
        with self.operation("unwatch"):
            return self.issues.unwatch(issue_id, person)

    # -- comments ---------------------------------------------------------------------

    def comment(self, issue_id: str, body: str, author: str = "") -> Comment:
        with self.operation("comment"):
            return self.comments_service.add(issue_id, body, author)

    def comments(self, issue_id: str) -> list[Comment]:
        return self.comments_service.for_issue(issue_id)

    # -- milestones -------------------------------------------------------------------

    @renamed_keyword()
    def add_milestone(self, workspace: str, name: str, due: str | None = None) -> Milestone:
        with self.operation("add milestone"):
            return self.milestones_service.create(workspace, name, due)

    def milestone(self, milestone_id: str) -> Milestone:
        return self.milestones_service.get(milestone_id)

    @renamed_keyword()
    def milestones(self, workspace: str | None = None, include_closed: bool = True) -> list[Milestone]:
        return self.milestones_service.all(workspace, include_closed)

    def milestone_issues(self, milestone_id: str) -> list[Issue]:
        return self.milestones_service.issues(milestone_id)

    def close_milestone(self, milestone_id: str) -> Milestone:
        with self.operation("close milestone"):
            return self.milestones_service.close(milestone_id)

    # -- finding ----------------------------------------------------------------------

    def find(self, query: str) -> list[Issue]:
        return self.finder.find(query)

    def label_counts(self) -> dict[str, int]:
        return self.label_index.counts()

    def save_filter(self, name: str, query: str, owner: str = "") -> SavedFilter:
        with self.operation("save filter"):
            return self.filters.save(name, query, owner)

    def saved_filter(self, name: str) -> SavedFilter:
        return self.filters.get(name)

    def saved_filters(self, owner: str | None = None) -> list[SavedFilter]:
        return self.filters.all(owner)

    def delete_filter(self, name: str) -> None:
        with self.operation("delete filter"):
            self.filters.delete(name)

    def run_filter(self, name: str) -> list[Issue]:
        return self.find(self.filters.get(name).query)

    # -- webhooks and mail --------------------------------------------------------------

    @renamed_keyword()
    def subscribe(
        self, url: str, events=("*",), workspace: str | None = None, secret: str | None = None
    ) -> Subscription:
        with self.operation("subscribe"):
            return self.webhooks.subscribe(url, events, workspace, secret)

    def unsubscribe(self, subscription_id: str) -> None:
        with self.operation("unsubscribe"):
            self.webhooks.unsubscribe(subscription_id)

    def subscriptions(self) -> list[Subscription]:
        return self.webhooks.subscriptions()

    def outbox(self, pending_only: bool = False) -> list[OutboxMessage]:
        return self.webhooks.outbox(pending_only)

    def mail(self, unsent_only: bool = True) -> list[Mail]:
        return self.mailer.queued(unsent_only)

    # -- undo -------------------------------------------------------------------------

    def undo(self) -> str:
        """Undo the last command; returns what it was ("add issue", ...). Sends nothing."""
        label = self.undo_log.undo()
        self.rebuild_indexes()
        return label

    def history(self) -> list[dict]:
        return self.undo_log.history()
