"""A small reference model of the parts of taskforge the rename touches, written straight
from the README: workspaces (name, archived, issue counter), issues (workspace, status,
labels, assignee), saved filters as stored, queries on workspace/status/label, and undo.
Plus `downgrade`, which turns a version 3 file back into what taskforge 2.x wrote."""

import copy
import re
from dataclasses import dataclass, field

TRANSITIONS = {
    "todo": ("in_progress", "closed"),
    "in_progress": ("todo", "review", "done"),
    "review": ("in_progress", "done"),
    "done": ("todo", "closed"),
    "closed": ("todo",),
}
RESOLVED = ("done", "closed")
OLD_TERM = re.compile(r"(?<!\S)(-?)project:", re.IGNORECASE)


@dataclass
class State:
    workspaces: dict = field(default_factory=dict)  # key -> {name, archived, next}
    issues: dict = field(default_factory=dict)  # id -> {ws, status, labels, assignee}
    filters: dict = field(default_factory=dict)  # name -> stored query


class Model:
    def __init__(self) -> None:
        self.state = State()
        self.undo_stack: list[State] = []

    def change(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.state))

    def undo(self) -> None:
        self.state = self.undo_stack.pop()

    # -- commands (each one called only when it changes something) ----------------------

    def add_workspace(self, key: str, name: str) -> None:
        self.change()
        self.state.workspaces[key] = {"name": name, "archived": False, "next": 1}

    def rename(self, key: str, name: str) -> None:
        self.change()
        self.state.workspaces[key]["name"] = name

    def set_archived(self, key: str, archived: bool) -> None:
        self.change()
        self.state.workspaces[key]["archived"] = archived

    def add_issue(self, key: str) -> str:
        self.change()
        number = self.state.workspaces[key]["next"]
        self.state.workspaces[key]["next"] = number + 1
        issue_id = f"{key}-{number}"
        self.state.issues[issue_id] = {"ws": key, "status": "todo", "labels": [], "assignee": ""}
        return issue_id

    def transition(self, issue_id: str, status: str) -> None:
        self.change()
        self.state.issues[issue_id]["status"] = status

    def label(self, issue_id: str, label: str) -> None:
        self.change()
        labels = self.state.issues[issue_id]["labels"]
        self.state.issues[issue_id]["labels"] = sorted({*labels, label})

    def assign(self, issue_id: str, person: str) -> None:
        self.change()
        self.state.issues[issue_id]["assignee"] = person

    def save_filter(self, name: str, query: str) -> None:
        self.change()
        self.state.filters[name] = OLD_TERM.sub(r"\1workspace:", query)

    # -- asking -------------------------------------------------------------------------

    def find(self, terms: list[tuple[str, tuple, bool]]) -> list[str]:
        """terms: (kind, values, negated) with kind "ws", "open", "status" or "label"."""
        hits = []
        for issue_id, issue in self.state.issues.items():
            ok = True
            for kind, values, negated in terms:
                if kind == "ws":
                    result = issue["ws"] in values
                elif kind == "open":
                    result = issue["status"] not in RESOLVED
                elif kind == "status":
                    result = issue["status"] in values
                else:
                    result = any(v in issue["labels"] for v in values)
                ok = ok and (result != negated)
            if ok:
                hits.append(issue_id)
        return sorted(hits, key=lambda i: (i.split("-")[0], int(i.split("-")[1])))


def downgrade(document: dict) -> dict:
    """A version 3 document as taskforge 2.x would have written it."""

    def table(name: str) -> str:
        return "projects" if name == "workspaces" else name

    def row(name: str, values: dict | None) -> dict | None:
        if values is None:
            return None
        values = dict(values)
        if name in ("issues", "milestones", "subscriptions") and "workspace" in values:
            values["project"] = values.pop("workspace")
        if name == "filters":
            values["query"] = re.sub(r"(?<!\S)(-?)workspace:", r"\1project:", values["query"])
        if name == "subscriptions":
            values["events"] = [e.replace("workspace.", "project.") for e in values["events"]]
        return values

    tables = {
        table(name): {key: row(name, values) for key, values in rows.items()}
        for name, rows in document["tables"].items()
    }
    undo = [
        {
            **entry,
            "label": entry["label"].replace("workspace", "project"),
            "changes": [
                {**change, "table": table(change["table"]), "before": row(change["table"], change["before"])}
                for change in entry["changes"]
            ],
        }
        for entry in document["undo"]
    ]
    return {"format": "taskforge", "version": 2, "tables": tables, "undo": undo}
