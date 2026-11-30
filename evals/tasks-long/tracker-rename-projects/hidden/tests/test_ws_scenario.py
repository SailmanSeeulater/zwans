"""Random histories of workspaces, issues, filters, queries, undo, reopening and reopening
as a 2.x file, using old and new names at random, checked after every step against
ws_model.Model."""

import json
import random
import warnings

import pytest
from conftest import keys_in
from taskforge import Tracker
from taskforge.clock import TickingClock
from taskforge.errors import Conflict, InvalidValue, NotFound
from ws_model import TRANSITIONS, Model, downgrade

KEYS = ["WEB", "API", "OPS", "MOB"]
NAMES = ["Website", "Public API", "Operations", "Mobile", "Storefront"]
PEOPLE = ["sam", "kim", ""]
LABELS = ["a", "b", "c"]
OPS = [
    "workspace", "rename", "archive", "issue", "move", "label", "assign",
    "filter", "find", "undo", "reopen", "downgrade",
]
WEIGHTS = [3, 2, 2, 6, 4, 2, 2, 2, 3, 3, 1, 1]
FIELDS_FIND = ["project", "workspace", "Project", "WORKSPACE"]
FIELDS_SAVE = ["project", "Project", "PROJECT", "workspace"]


def quietly(call):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return call()


def random_query(rng: random.Random, fields: list[str]) -> tuple[str, list]:
    words, terms = [], []
    keys = tuple(rng.sample(KEYS, rng.randint(1, 2)))
    negated = rng.random() < 0.3
    spelled = ",".join(k.lower() if rng.random() < 0.3 else k for k in keys)
    words.append(f"{'-' if negated else ''}{rng.choice(fields)}:{spelled}")
    terms.append(("ws", keys, negated))
    extra = rng.choice(["", "open", "status", "label"])
    if extra == "open":
        words.append("is:open")
        terms.append(("open", (), False))
    elif extra == "status":
        status = rng.choice(list(TRANSITIONS))
        words.append(f"status:{status}")
        terms.append(("status", (status,), False))
    elif extra == "label":
        label = rng.choice(LABELS)
        words.append(f"label:{label}")
        terms.append(("label", (label,), False))
    rng.shuffle(words)
    return " ".join(words), terms


def check(tracker: Tracker, model: Model, rng: random.Random) -> None:
    state = model.state
    listed = quietly(
        lambda: rng.choice(
            [lambda: tracker.workspaces(include_archived=True), lambda: tracker.projects(include_archived=True)]
        )()
    )
    assert [w.key for w in listed] == sorted(state.workspaces)
    for workspace in listed:
        expected = state.workspaces[workspace.key]
        assert (workspace.name, workspace.archived) == (expected["name"], expected["archived"])
    for issue_id, expected in state.issues.items():
        issue = tracker.issue(issue_id)
        assert issue.workspace == expected["ws"], issue_id
        assert (issue.status, issue.labels, issue.assignee) == (
            expected["status"], expected["labels"], expected["assignee"],
        ), issue_id
    assert len(tracker.list_issues()) == len(state.issues)
    assert {f.name: f.query for f in tracker.saved_filters()} == state.filters
    if state.workspaces:
        key = rng.choice(sorted(state.workspaces))
        mine = sorted(i for i, v in state.issues.items() if v["ws"] == key)
        assert sorted(i.id for i in tracker.list_issues(workspace=key)) == mine
    query, terms = random_query(rng, FIELDS_FIND)
    assert [i.id for i in tracker.find(query)] == model.find(terms), query
    assert all("project" not in entry["label"] for entry in tracker.history())


def pick_issue(rng: random.Random, model: Model) -> str | None:
    return rng.choice(sorted(model.state.issues)) if model.state.issues else None


@pytest.mark.parametrize("seed", range(8))
def test_random_history(seed: int, tmp_path) -> None:
    rng = random.Random(seed)
    path = tmp_path / "t.json"
    clock = TickingClock("2026-03-02T09:00:00Z", step=7)
    tracker = Tracker.open(path, clock=clock)
    model = Model()

    for step in range(45):
        op = rng.choices(OPS, WEIGHTS)[0] if model.state.workspaces else "workspace"
        old = rng.random() < 0.5
        if op == "workspace":
            key, name = rng.choice(KEYS), rng.choice(NAMES)
            add = tracker.add_project if old else tracker.add_workspace
            if key in model.state.workspaces:
                with pytest.raises(Conflict):
                    quietly(lambda: add(key, name))
            else:
                made = quietly(lambda: add(key, name))
                assert made.key == key
                model.add_workspace(key, name)
        elif op == "rename":
            key, name = rng.choice(KEYS), rng.choice(NAMES)
            update = tracker.update_project if old else tracker.update_workspace
            if key not in model.state.workspaces:
                with pytest.raises(NotFound):
                    quietly(lambda: update(key, name=name))
                continue
            quietly(lambda: update(key, name=name))
            if model.state.workspaces[key]["name"] != name:
                model.rename(key, name)
        elif op == "archive":
            key = rng.choice(sorted(model.state.workspaces))
            archived = rng.random() < 0.5
            name = ("archive" if archived else "unarchive") + ("_project" if old else "_workspace")
            quietly(lambda: getattr(tracker, name)(key))
            if model.state.workspaces[key]["archived"] != archived:
                model.set_archived(key, archived)
        elif op == "issue":
            key = rng.choice([*KEYS, "ZZ"])
            how = rng.choice(["positional", "workspace", "project"])
            if how == "positional":
                call = lambda: tracker.add_issue(key, f"Issue {step}")  # noqa: E731
            else:
                call = lambda: tracker.add_issue(title=f"Issue {step}", **{how: key})  # noqa: E731
            if key not in model.state.workspaces:
                with pytest.raises(NotFound):
                    quietly(call)
            elif model.state.workspaces[key]["archived"]:
                with pytest.raises(InvalidValue):
                    quietly(call)
            else:
                issue = quietly(call)
                assert issue.id == model.add_issue(key)
        elif op == "move":
            issue_id = pick_issue(rng, model)
            if issue_id is None:
                continue
            status = rng.choice(TRANSITIONS[model.state.issues[issue_id]["status"]])
            tracker.transition(issue_id, status)
            model.transition(issue_id, status)
        elif op == "label":
            issue_id = pick_issue(rng, model)
            if issue_id is None:
                continue
            label = rng.choice(LABELS)
            tracker.label(issue_id, label)
            if label not in model.state.issues[issue_id]["labels"]:
                model.label(issue_id, label)
        elif op == "assign":
            issue_id = pick_issue(rng, model)
            if issue_id is None:
                continue
            person = rng.choice(PEOPLE)
            tracker.assign(issue_id, person)
            if model.state.issues[issue_id]["assignee"] != person:
                model.assign(issue_id, person)
        elif op == "filter":
            query, _ = random_query(rng, FIELDS_SAVE)
            tracker.save_filter(f"f{step}", query)
            model.save_filter(f"f{step}", query)
        elif op == "find":
            query, terms = random_query(rng, FIELDS_FIND)
            assert [i.id for i in tracker.find(query)] == model.find(terms), query
        elif op == "undo":
            if not model.undo_stack:
                continue
            tracker.undo()
            model.undo()
        elif op == "reopen":
            tracker.save()
            document = json.loads(path.read_text())
            assert document["version"] == 3
            assert "projects" not in document["tables"]
            assert not {"project", "projects"} & keys_in(document["undo"])
            tracker = Tracker.open(path, clock=clock)
        elif op == "downgrade":
            tracker.save()
            path.write_text(json.dumps(downgrade(json.loads(path.read_text()))))
            tracker = Tracker.open(path, clock=clock)
        check(tracker, model, rng)
