"""Random histories of members, languages, lending, holds, daily runs, undo and reopening.

A small model keeps the languages (each member's preference and the library's default)
and the undo stack of them. After every step: every member's language and the default
match the model; every notice written by the step is in the language the model says, with
the greeting, sign-off and (where it has no other parameters) subject in that language;
and `member show` through the CLI, with a randomly chosen --lang / SHELFWISE_LANG / neither,
speaks the language the README's precedence gives.
"""

import copy
import os
import random
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from io import StringIO

import pytest
from conftest import expect
from shelfwise import FixedClock, Library
from shelfwise.cli.main import main
from shelfwise.errors import LibraryError, NothingToUndo

CODES = ["en", "de", "pl", "fr"]
LIB = "Shelfwise Library"
OPS = ["member", "language", "default", "checkout", "checkin", "hold", "daily", "undo", "reopen"]
WEIGHTS = [3, 3, 2, 5, 4, 3, 2, 2, 1]


class Model:
    def __init__(self) -> None:
        self.state = {"default": "en", "members": {}}
        self.stack: list[dict] = []

    def lang_for(self, member_id: str) -> str:
        return self.state["members"][member_id] or self.state["default"]

    def push(self) -> None:
        self.stack.append(copy.deepcopy(self.state))

    def undo(self) -> None:
        # Undoing past the first step of the test only takes back the setup.
        if self.stack:
            self.stack.pop()
        self.state = copy.deepcopy(self.stack[-1]) if self.stack else self.fresh()

    def fresh(self) -> dict:
        return {"default": "en", "members": {}}


def run_cli(path, today: date, argv: list[str], env_lang: str | None) -> tuple[int, str]:
    out, err = StringIO(), StringIO()
    saved = {key: os.environ.get(key) for key in ("SHELFWISE_LANG", "SHELFWISE_TODAY")}
    os.environ["SHELFWISE_TODAY"] = today.isoformat()
    if env_lang is None:
        os.environ.pop("SHELFWISE_LANG", None)
    else:
        os.environ["SHELFWISE_LANG"] = env_lang
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--db", str(path), *argv])
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return code, out.getvalue()


def check_notice(notice, model: Model, lib: Library) -> None:
    lang = model.lang_for(notice.member_id)
    member = lib.member(notice.member_id)
    assert notice.language == lang, notice
    parts = notice.body.split("\n\n")
    assert parts[0] == expect(lang, "notice.greeting", name=member.name), notice
    assert parts[-1] == expect(lang, "notice.signoff", library=LIB), notice
    if notice.kind == "welcome":
        assert notice.subject == expect(lang, "notice.welcome.subject", library=LIB)
    elif notice.kind == "blocked":
        assert notice.subject == expect(lang, "notice.blocked.subject")
    elif notice.kind == "due_soon":
        items = parts[2].count("\n") + 1
        assert notice.subject == expect(lang, "notice.due_soon.subject", count=items)


def check(lib: Library, model: Model, seen_notices: int, rng: random.Random, path) -> int:
    assert lib.default_language == model.state["default"]
    for member_id, lang in model.state["members"].items():
        assert lib.member(member_id).language == lang, member_id
    notices = lib.notices_of()
    for notice in notices[seen_notices:]:
        check_notice(notice, model, lib)
    if model.state["members"] and rng.random() < 0.5:
        lib.save()
        member_id = rng.choice(sorted(model.state["members"]))
        flag = rng.choice([None, *CODES])
        env = rng.choice([None, "", *CODES])
        argv = ["--lang", flag] if flag else []
        code, out = run_cli(path, lib.today(), [*argv, "member", "show", member_id], env)
        lang = flag or env or model.state["default"]
        member = lib.member(member_id)
        loans = len(lib.loans_of(member_id))
        assert code == 0
        lines = out.splitlines()
        assert lines[1] == "  " + expect(lang, "member.card", card=member.card)
        assert lines[-2] == "  " + expect(lang, "member.loans", count=loans)
    return len(notices)


def setup(lib: Library) -> None:
    lib.add_branch("MAIN", "Main Library")
    lib.add_branch("EAST", "East Branch")
    for number in range(4):
        title = lib.add_title(f"Book {number}", author="Someone")
        lib.add_copy(title.id, "MAIN")
        lib.add_copy(title.id, "EAST")
    lib.set_policy("max_loans", 3)


@pytest.mark.parametrize("seed_value", range(8))
def test_random_history(seed_value, tmp_path) -> None:
    rng = random.Random(seed_value)
    path = tmp_path / "library.json"
    clock = FixedClock("2026-03-02")
    lib = Library.open(path, clock=clock)
    setup(lib)
    model = Model()
    model.stack = []
    seen = 0
    members: list[str] = []
    for step in range(70):
        op = rng.choices(OPS, WEIGHTS)[0]
        before = lib.history.entries()
        try:
            if op == "member" or not members:
                card = f"{500000 + len(members) + step * 10}"
                lang = rng.choice([None, *CODES])
                member = lib.add_member(f"Member {step}", card, language=lang)
                members.append(member.id)
                model.state["members"][member.id] = lang
            elif op == "language":
                member_id = rng.choice(members)
                lang = rng.choice(["", *CODES])
                lib.update_member(member_id, language=lang)
                model.state["members"][member_id] = lang or None
            elif op == "default":
                lang = rng.choice(CODES)
                lib.set_default_language(lang)
                model.state["default"] = lang
            elif op == "checkout":
                free = [
                    c.barcode
                    for t in lib.catalogue.titles()
                    for c in lib.catalogue.copies_of(t.id)
                    if c.status in ("available", "on_hold_shelf")
                ]
                if free:
                    lib.checkout(rng.choice(free), rng.choice(members))
            elif op == "checkin":
                clock.advance(rng.choice([0, 3, 10, 20, 25]))
                out = [
                    lib.copy(loan.copy_id).barcode
                    for member_id in members
                    for loan in lib.loans_of(member_id)
                ]
                if out:
                    lib.checkin(rng.choice(out), rng.choice(["MAIN", "EAST"]))
            elif op == "hold":
                title = rng.choice(lib.catalogue.titles())
                lib.place_hold(title.id, rng.choice(members), rng.choice(["MAIN", "EAST"]))
            elif op == "daily":
                clock.advance(rng.choice([1, 5, 15]))
                from shelfwise.jobs.daily import run_daily

                run_daily(lib)
            elif op == "undo":
                try:
                    lib.undo()
                except NothingToUndo:
                    pass
                else:
                    model.undo()
                    seen = len(lib.notices_of())
                    seen = check(lib, model, seen, rng, path)
                    continue
            elif op == "reopen":
                lib.save()
                lib = Library.open(path, clock=clock)
        except LibraryError:
            pass
        if lib.history.entries() != before:
            model.push()
        seen = check(lib, model, seen, rng, path)
    assert len(lib.notices_of()) > 10
    assert {n.language for n in lib.notices_of()} - {"en"}
