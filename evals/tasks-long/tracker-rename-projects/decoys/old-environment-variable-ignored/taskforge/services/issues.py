"""Issues: filing, editing, assigning, labelling, watching and moving through the workflow."""

from taskforge import ids, workflow
from taskforge.errors import InvalidValue, NotFound
from taskforge.models import Issue, Milestone
from taskforge.payloads import issue_payload, transition_payload, with_changes
from taskforge.services.base import Service
from taskforge.services.projects import WorkspaceService
from taskforge.text import clean_label

EDITABLE = ("title", "description", "type", "priority", "estimate", "milestone_id", "reporter")


def clean_labels(labels) -> list[str]:
    cleaned = set()
    for label in labels:
        try:
            cleaned.add(clean_label(label))
        except ValueError:
            raise InvalidValue(f"{label!r} is not a label (letters, digits, - _ .).") from None
    return sorted(cleaned)


def check_estimate(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        points = int(value)
    except (TypeError, ValueError):
        raise InvalidValue(f"{value!r} is not a number of points.") from None
    if points < 0:
        raise InvalidValue("An estimate can't be negative.")
    return points


class IssueService(Service):
    def __init__(self, *args, workspaces: WorkspaceService) -> None:
        super().__init__(*args)
        self.workspaces = workspaces

    # -- looking up -------------------------------------------------------------------

    def get(self, issue_id: str) -> Issue:
        try:
            key = ids.normalize_issue_id(issue_id)
        except InvalidValue:
            raise NotFound("issue", issue_id) from None
        row = self.store.get("issues", key)
        if row is None:
            raise NotFound("issue", issue_id)
        return Issue.from_row(row)

    def all(
        self,
        workspace: str | None = None,
        status: str | None = None,
        assignee: str | None = None,
        open_only: bool = False,
    ) -> list[Issue]:
        if workspace is not None:
            workspace = self.workspaces.get(workspace).key
        if status is not None:
            status = workflow.check_status(status)
        issues = []
        for row in self.store.rows("issues"):
            issue = Issue.from_row(row)
            if workspace is not None and issue.workspace != workspace:
                continue
            if status is not None and issue.status != status:
                continue
            if assignee is not None and issue.assignee != assignee:
                continue
            if open_only and not issue.open:
                continue
            issues.append(issue)
        return issues

    def _milestone(self, milestone_id: str | None, workspace: str) -> str | None:
        if not milestone_id:
            return None
        row = self.store.get("milestones", milestone_id)
        if row is None:
            raise NotFound("milestone", milestone_id)
        milestone = Milestone.from_row(row)
        if milestone.workspace != workspace:
            raise InvalidValue(
                f"Milestone {milestone.id} belongs to workspace {milestone.workspace}, not {workspace}."
            )
        return milestone.id

    # -- changes ----------------------------------------------------------------------

    def create(
        self,
        workspace: str,
        title: str,
        type: str = "task",
        priority: str = "medium",
        description: str = "",
        assignee: str = "",
        reporter: str = "",
        labels=(),
        estimate=None,
        milestone_id: str | None = None,
    ) -> Issue:
        owner = self.workspaces.open_workspace(workspace)
        title = title.strip()
        if not title:
            raise InvalidValue("An issue needs a title.")
        number = self.workspaces.allocate_number(owner.key)
        now = self.clock()
        issue = Issue(
            id=ids.issue_id(owner.key, number),
            workspace=owner.key,
            title=title,
            type=workflow.check_type(type),
            priority=workflow.check_priority(priority),
            description=description.strip(),
            assignee=assignee.strip(),
            reporter=reporter.strip(),
            labels=clean_labels(labels),
            estimate=check_estimate(estimate),
            milestone_id=self._milestone(milestone_id, owner.key),
            watchers=sorted({name for name in (assignee.strip(), reporter.strip()) if name}),
            created_at=now,
            updated_at=now,
        )
        self.store.put("issues", issue.to_row())
        self.emit("issue.created", issue_payload(issue), issue.workspace, issue.id)
        return issue

    def save(self, issue: Issue, changed: list[str]) -> Issue:
        if not changed:
            return issue
        issue.updated_at = self.clock()
        self.store.put("issues", issue.to_row())
        self.emit("issue.updated", with_changes(issue_payload(issue), changed), issue.workspace, issue.id)
        return issue

    def update(self, issue_id: str, **changes) -> Issue:
        issue = self.get(issue_id)
        unknown = sorted(set(changes) - set(EDITABLE))
        if unknown:
            raise InvalidValue(f"Can't change {unknown[0]!r} of an issue.")
        changed = []
        for name, value in changes.items():
            if name == "title":
                value = str(value).strip()
                if not value:
                    raise InvalidValue("An issue needs a title.")
            elif name == "type":
                value = workflow.check_type(value)
            elif name == "priority":
                value = workflow.check_priority(value)
            elif name == "estimate":
                value = check_estimate(value)
            elif name == "milestone_id":
                value = self._milestone(value, issue.workspace)
            else:
                value = str(value).strip()
            if getattr(issue, name) != value:
                setattr(issue, name, value)
                changed.append(name)
        return self.save(issue, changed)

    def assign(self, issue_id: str, assignee: str | None) -> Issue:
        issue = self.get(issue_id)
        assignee = (assignee or "").strip()
        if issue.assignee == assignee:
            return issue
        issue.assignee = assignee
        if assignee and assignee not in issue.watchers:
            issue.watchers = sorted([*issue.watchers, assignee])
        issue.updated_at = self.clock()
        self.store.put("issues", issue.to_row())
        self.emit("issue.assigned", issue_payload(issue), issue.workspace, issue.id)
        return issue

    def transition(self, issue_id: str, status: str, force: bool = False) -> Issue:
        issue = self.get(issue_id)
        target = workflow.check_status(status)
        if target == issue.status:
            return issue
        if not force:
            workflow.check_move(issue.id, issue.status, target)
        before = issue.status
        issue.status = target
        now = self.clock()
        issue.updated_at = now
        if workflow.is_resolved(target) and not workflow.is_resolved(before):
            issue.resolved_at = now
        elif not workflow.is_resolved(target):
            issue.resolved_at = None
        self.store.put("issues", issue.to_row())
        self.emit("issue.transitioned", transition_payload(issue, before, target), issue.workspace, issue.id)
        return issue

    def label(self, issue_id: str, *labels: str) -> Issue:
        issue = self.get(issue_id)
        wanted = sorted(set(issue.labels) | set(clean_labels(labels)))
        if wanted == issue.labels:
            return issue
        issue.labels = wanted
        return self.save(issue, ["labels"])

    def unlabel(self, issue_id: str, *labels: str) -> Issue:
        issue = self.get(issue_id)
        wanted = sorted(set(issue.labels) - set(clean_labels(labels)))
        if wanted == issue.labels:
            return issue
        issue.labels = wanted
        return self.save(issue, ["labels"])

    def watch(self, issue_id: str, person: str) -> Issue:
        issue = self.get(issue_id)
        person = person.strip()
        if not person or person in issue.watchers:
            return issue
        issue.watchers = sorted([*issue.watchers, person])
        self.store.put("issues", issue.to_row())
        return issue

    def unwatch(self, issue_id: str, person: str) -> Issue:
        issue = self.get(issue_id)
        if person not in issue.watchers:
            return issue
        issue.watchers = [name for name in issue.watchers if name != person]
        self.store.put("issues", issue.to_row())
        return issue
