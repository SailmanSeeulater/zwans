"""Random histories of candidates, applications, notes, undo, reopening, forgetting and
changing actors, with the trail checked after every step against audit_model.Model:
the entries each step writes, the numbering, redaction, forgetting, and that replaying the
trail's diffs gives back each candidate's current name, emails, tags and status."""

import json
import random

import pytest
from audit_model import Model
from conftest import dump
from hirelane import Hirelane
from hirelane.clock import TickingClock
from hirelane.config import Settings
from hirelane.errors import HirelaneError

NAMES = ["Ada Lovelace", "Grace Hopper", "Alan Turing", "Edsger Dijkstra", "Barbara Liskov"]
TAGS = ["python", "remote", "senior"]
STAGES = ["applied", "screen", "interview", "offer"]
ACTORS = ["sam", "kim", "lee"]
JOBS = ["j1", "j2"]
OPS = [
    "add",
    "rename",
    "phone",
    "salary",
    "email",
    "tag",
    "untag",
    "apply",
    "move",
    "reject",
    "note",
    "edit",
    "unnote",
    "undo",
    "reopen",
    "forget",
    "actor",
]
WEIGHTS = [5, 3, 3, 2, 2, 3, 2, 4, 4, 1, 3, 2, 1, 3, 1, 1, 2]
SENSITIVE = {"phone", "birth_date", "address", "salary_expectation"}


class World:
    def __init__(self, tmp_path, seed: int) -> None:
        self.rng = random.Random(seed)
        self.path = tmp_path / f"scenario-{seed}.json"
        self.clock = TickingClock("2026-03-01T09:00:00Z", step=30)
        self.settings = Settings(undo_limit=500)
        self.hl = Hirelane.open(self.path, clock=self.clock, settings=self.settings, actor="sam")
        self.model = Model()
        self.secrets: set[str] = set()
        self.counter = 0
        for title in ("Analyst", "Engineer"):
            self.hl.add_job(title, openings=50)
        # Forgetting someone empties the undo history, so the model starts in step.
        self.hl.forget_candidate(self.hl.add_candidate("Nobody").id)
        self.model.state.first_candidate = 2
        self.seen = len(self.hl.audit())

    def fresh(self, kind: str) -> str:
        self.counter += 1
        return f"{kind}{self.counter}"

    def name(self) -> str:
        """Names are never shared, so forgetting one candidate scrubs nobody else."""
        return f"{self.rng.choice(NAMES)} ({self.fresh('')})"

    def active(self) -> list[str]:
        return [c for c, row in self.model.state.candidates.items() if row["status"] == "active"]

    def expect(self, entries, action: str, actor: str | None = None) -> None:
        trail = self.hl.audit()
        new = trail[self.seen :]
        self.seen = len(trail)
        actor = actor or self.hl.actor
        got = [(e.record_type, e.record_id, e.change, e.candidate) for e in new]
        assert got == list(entries or [])
        for entry in new:
            assert entry.action == action
            assert entry.actor == actor
        assert len({e.op for e in new}) <= 1

    # -- steps --------------------------------------------------------------------------

    def step(self, op: str) -> None:
        rng, model, hl = self.rng, self.model, self.hl
        active = self.active()
        if op == "add":
            name, phone = self.name(), f"+1 555 {self.fresh('9')[1:]:0>4}"
            salary = 40000 + 7 * self.counter
            email = f"{self.fresh('p')}@mail.example"
            before = model.begin()
            cid = model.state.next_id("candidates")
            model.state.candidates[cid] = {
                "name": name,
                "emails": [email],
                "phone": phone,
                "salary": salary,
                "tags": [],
                "status": "active",
            }
            self.secrets |= {phone, str(salary)}
            hl.add_candidate(name, emails=[email], phone=phone, salary_expectation=salary)
            self.expect(model.commit(before), "candidate.create")
        elif op in ("rename", "phone", "salary", "email") and active:
            cid = rng.choice(active)
            row = model.state.candidates[cid]
            before = model.begin()
            # Every update here really changes something (no-op updates are tested elsewhere).
            if op == "rename":
                value = self.name()
                row["name"] = value
                hl.update_candidate(cid, name=value)
            elif op == "phone":
                value = f"+1 555 {self.fresh('8')[1:]:0>4}"
                self.secrets.add(value)
                row["phone"] = value
                hl.update_candidate(cid, phone=value)
            elif op == "salary":
                value = 50000 + 11 * self.counter
                self.counter += 1
                if row["salary"] is not None and rng.random() < 0.4:
                    value = None
                else:
                    self.secrets.add(str(value))
                row["salary"] = value
                hl.update_candidate(cid, salary_expectation=value)
            else:
                value = [f"{self.fresh('q')}@mail.example"]
                if row["emails"] and rng.random() < 0.4:
                    value = []
                row["emails"] = value
                hl.update_candidate(cid, emails=value)
            self.expect(model.commit(before), "candidate.update")
        elif op in ("tag", "untag") and active:
            cid, tag = rng.choice(active), rng.choice(TAGS)
            row = model.state.candidates[cid]
            before = model.begin()
            if op == "tag":
                changed = tag not in row["tags"]
                row["tags"] = sorted(set(row["tags"]) | {tag})
                hl.tag(cid, tag)
            else:
                changed = tag in row["tags"]
                row["tags"] = [t for t in row["tags"] if t != tag]
                hl.untag(cid, tag)
            self.expect(model.commit(before, undo_step=changed), f"candidate.{op}")
        elif op == "apply" and active:
            cid, job = rng.choice(active), rng.choice(JOBS)
            taken = any(
                a["candidate"] == cid and a["job"] == job
                for a in model.state.applications.values()
            )
            if taken:
                with pytest.raises(HirelaneError):
                    hl.apply(cid, job)
                self.expect([], "application.create")
                return
            before = model.begin()
            aid = model.state.next_id("applications")
            model.state.applications[aid] = {"candidate": cid, "job": job, "stage": "applied"}
            hl.apply(cid, job)
            self.expect(model.commit(before), "application.create")
        elif op in ("move", "reject") and model.state.applications:
            aid = rng.choice(sorted(model.state.applications))
            row = model.state.applications[aid]
            if row["stage"] not in STAGES:
                with pytest.raises(HirelaneError):
                    hl.move(aid, "screen") if op == "move" else hl.reject(aid)
                self.expect([], "application.move")
                return
            before = model.begin()
            if op == "move":
                stage = rng.choice(STAGES)
                changed = stage != row["stage"]
                if changed:
                    row["stage"], row["steps"] = stage, row.get("steps", 0) + 1
                hl.move(aid, stage)
                self.expect(model.commit(before, undo_step=changed), "application.move")
            else:
                row["stage"] = "rejected"
                hl.reject(aid)
                self.expect(model.commit(before), "application.reject")
        elif op == "note" and active:
            cid = rng.choice(active)
            text = f"note {self.fresh('w')} {rng.choice(NAMES).split()[1]}"
            before = model.begin()
            nid = model.state.next_id("notes")
            model.state.notes[nid] = {"candidate": cid, "text": text, "edits": 0}
            hl.add_note(cid, text)
            self.expect(model.commit(before), "note.add")
        elif op in ("edit", "unnote") and model.state.notes:
            nid = rng.choice(sorted(model.state.notes))
            before = model.begin()
            if op == "edit":
                note = model.state.notes[nid]
                note["text"], note["edits"] = f"edited {self.fresh('e')}", note["edits"] + 1
                hl.edit_note(nid, note["text"])
                self.expect(model.commit(before), "note.edit")
            else:
                del model.state.notes[nid]
                hl.delete_note(nid)
                self.expect(model.commit(before), "note.delete")
        elif op == "undo":
            expected = model.undo()
            if expected is None:
                with pytest.raises(HirelaneError):
                    hl.undo()
                self.expect([], "undo")
            else:
                hl.undo()
                self.expect(expected, "undo")
        elif op == "reopen":
            hl.save()
            actor = rng.choice(ACTORS)
            self.hl = Hirelane.open(self.path, clock=self.clock, settings=self.settings, actor=actor)
            assert dump(self.hl) == dump(hl)
        elif op == "forget" and active:
            cid = rng.choice(active)
            before = model.forget(cid)
            hl.forget_candidate(cid)
            entries = model.commit(before, undo_step=False)
            model.stack.clear()
            self.expect(entries, "candidate.forget")
        elif op == "actor":
            hl.actor = rng.choice(ACTORS)

    # -- checks -------------------------------------------------------------------------

    def check(self) -> None:
        trail = self.hl.audit()
        assert [e.seq for e in trail] == list(range(1, len(trail) + 1))
        ops = [e.op for e in trail]
        assert all(b - a in (0, 1) for a, b in zip(ops, ops[1:], strict=False))
        text = json.dumps([e.to_dict() for e in trail])
        for secret in self.secrets:
            assert secret not in text, secret
        for entry in trail:
            for name in SENSITIVE & set(entry.diff):
                assert entry.diff[name] == ["[redacted]", "[redacted]"]
        replayed: dict[str, dict] = {}
        for entry in trail:
            if entry.record_type != "candidate":
                continue
            row = replayed.setdefault(entry.record_id, {})
            for name, (_, new) in entry.diff.items():
                row[name] = new
        for cid, expected in self.model.state.candidates.items():
            candidate = self.hl.candidate(cid)
            assert candidate.name == expected["name"]
            assert candidate.emails == expected["emails"]
            assert candidate.tags == expected["tags"]
            got = replayed[cid]
            assert got["name"] == expected["name"], cid
            assert got["emails"] == expected["emails"], cid
            assert got.get("tags") == expected["tags"], cid
            assert got["status"] == expected["status"], cid
            if expected["status"] == "forgotten":
                for gone in self.model.personal[cid] - {"[forgotten]"}:
                    assert gone not in text, (cid, gone)


@pytest.mark.parametrize("seed", range(6))
def test_random_history(tmp_path, seed) -> None:
    world = World(tmp_path, seed)
    for _ in range(70):
        world.step(world.rng.choices(OPS, WEIGHTS)[0])
        world.check()
