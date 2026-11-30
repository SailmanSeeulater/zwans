"""Milestones: a named target date inside one workspace, with issues assigned to it."""

from taskforge import ids
from taskforge.clock import parse_date
from taskforge.errors import Conflict, InvalidValue, NotFound
from taskforge.models import Issue, Milestone
from taskforge.payloads import milestone_payload
from taskforge.services.base import Service
from taskforge.services.projects import WorkspaceService


def check_due(due: str | None) -> str | None:
    if not due:
        return None
    try:
        return parse_date(due).isoformat()
    except ValueError:
        raise InvalidValue(f"{due!r} is not a date (YYYY-MM-DD).") from None


class MilestoneService(Service):
    def __init__(self, *args, workspaces: WorkspaceService) -> None:
        super().__init__(*args)
        self.workspaces = workspaces

    def create(self, workspace: str, name: str, due: str | None = None) -> Milestone:
        owner = self.workspaces.open_workspace(workspace)
        name = name.strip()
        if not name:
            raise InvalidValue("A milestone needs a name.")
        for row in self.store.find("milestones", workspace=owner.key):
            if row["name"].casefold() == name.casefold():
                raise Conflict(f"Workspace {owner.key} already has a milestone {name!r}.")
        milestone = Milestone(
            id=ids.next_id(self.store, "milestones"),
            workspace=owner.key,
            name=name,
            due=check_due(due),
            created_at=self.clock(),
        )
        self.store.put("milestones", milestone.to_row())
        self.emit("milestone.created", milestone_payload(milestone), owner.key)
        return milestone

    def get(self, milestone_id: str) -> Milestone:
        row = self.store.get("milestones", milestone_id)
        if row is None:
            raise NotFound("milestone", milestone_id)
        return Milestone.from_row(row)

    def find(self, workspace: str, name: str) -> Milestone:
        """The milestone of a workspace with this name (ignoring case) or id."""
        key = self.workspaces.get(workspace).key
        for row in self.store.find("milestones", workspace=key):
            if row["id"] == name or row["name"].casefold() == name.strip().casefold():
                return Milestone.from_row(row)
        raise NotFound("milestone", name)

    def all(self, workspace: str | None = None, include_closed: bool = True) -> list[Milestone]:
        key = self.workspaces.get(workspace).key if workspace is not None else None
        milestones = [Milestone.from_row(row) for row in self.store.rows("milestones")]
        return [
            m
            for m in milestones
            if (key is None or m.workspace == key) and (include_closed or not m.closed)
        ]

    def issues(self, milestone_id: str) -> list[Issue]:
        milestone = self.get(milestone_id)
        return [Issue.from_row(row) for row in self.store.find("issues", milestone_id=milestone.id)]

    def close(self, milestone_id: str) -> Milestone:
        milestone = self.get(milestone_id)
        if milestone.closed:
            return milestone
        milestone.closed = True
        milestone.closed_at = self.clock()
        self.store.put("milestones", milestone.to_row())
        self.emit("milestone.closed", milestone_payload(milestone), milestone.workspace)
        return milestone
