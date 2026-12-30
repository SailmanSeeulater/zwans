"""Runs with nobody there that stop at a call needing the person's OK (waiting.py), and go on
once they answer: in the terminal, the web UI, or `zwans schedule answer`."""

import asyncio
import functools
import json
import os
import re
import sys
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from zwans import copies, schedules
from zwans.cli import app as cli_app
from zwans.cli import approval
from zwans.cli import schedule as schedule_cli
from zwans.cli.app import app
from zwans.config import Config
from zwans.events import Event, ToolCallRequested, TurnStarted
from zwans.messages import Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.policy.engine import Approval, PermissionRequest
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.runtime import OpenedSession, open_session
from zwans.store import SessionStore
from zwans.waiting import EXIT_WAITING, AnsweredElsewhere, Waiting


def plays[**P](test: Callable[P, Coroutine[Any, Any, None]]) -> Callable[P, None]:
    """Runs an async test; pytest still sees which fixtures it wants."""

    @functools.wraps(test)
    def run(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def use(*calls: tuple[str, str, dict[str, Any]]) -> ModelResponse:
    blocks = [ToolUseBlock(id=i, name=name, input=args) for i, name, args in calls]
    return ModelResponse(content=[*blocks], stop_reason="tool_use", model="claude-haiku-5-5")


def write(call: str, path: str, content: str = "new\n") -> tuple[str, str, dict[str, Any]]:
    return (call, "Write", {"path": path, "content": content})


def say(text: str) -> ModelResponse:
    return ModelResponse(
        content=[TextBlock(text=text)], stop_reason="end_turn", model="claude-haiku-5-5"
    )


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "notes.txt").write_text("keep\n")
    return root


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


class Run:
    """Opens the same saved session again and again, as separate processes would."""

    def __init__(self, home: Path, workspace: Path) -> None:
        self.config = Config(home=home, checkpoints=False, lsp=False, web=False)
        self.workspace = workspace
        self.id = ""
        self.events: list[Event] = []
        self.provider = FakeProvider([])

    def open(self, *script: ModelResponse, schedule: str = "", **options: Any) -> OpenedSession:
        self.provider = FakeProvider(list(script))
        self.events = []
        opened = open_session(
            self.config,
            {},
            workspace=self.workspace,
            resume=self.id or None,
            make_provider=lambda config, model: self.provider,
            listeners=[self.events.append],
            schedule=schedule,
            **options,
        )
        self.id = opened.id
        return opened

    async def start(self, *script: ModelResponse, **options: Any) -> str:
        """The scheduled run, up to where it ends or waits."""
        opened = self.open(*script, schedule="nightly", **options)
        try:
            return await opened.session.send("Tidy up")
        finally:
            await opened.close()

    async def answer(self, approval: Approval, *script: ModelResponse, **options: Any) -> str:
        opened = self.open(*script, **options)
        try:
            return await opened.session.carry_on(opened.session.take_waiting(), approval)
        finally:
            await opened.close()

    def saved(self) -> Waiting | None:
        store = SessionStore(self.config.home / "sessions.db")
        try:
            return Waiting.from_dict(store.get(self.id).waiting)
        finally:
            store.close()

    def messages(self) -> list[Message]:
        store = SessionStore(self.config.home / "sessions.db")
        try:
            return store.load_messages(self.id)
        finally:
            store.close()

    def results(self) -> dict[str, str]:
        return {
            block.tool_use_id: block.text()
            for message in self.messages()
            for block in message.content
            if isinstance(block, ToolResultBlock)
        }


@pytest.fixture
def run(home: Path, workspace: Path) -> Run:
    return Run(home, workspace)


# -- stopping and going on


@plays
async def test_a_run_waits_with_nothing_done_and_goes_on_once_allowed(
    run: Run, workspace: Path
) -> None:
    assert await run.start(use(write("w1", "a.txt")), say("unused"), mode="ask") == "waiting"
    assert not (workspace / "a.txt").exists()
    waiting = run.saved()
    assert waiting is not None
    assert (waiting.name, waiting.tool, waiting.call_id) == ("nightly", "Write", "w1")
    assert waiting.preview is not None and "+new" in waiting.preview
    assert run.messages()[-1].role == "assistant"  # still ends in the call

    assert await run.answer(Approval.ONCE, say("Tidied.")) == "end_turn"
    assert (workspace / "a.txt").read_text() == "new\n"
    assert run.saved() is None
    messages = run.messages()
    assert [m.role for m in messages] == ["user", "assistant", "user", "assistant"]
    assert {m.turn for m in messages} == {1}  # one turn, not two
    # It isn't started or shown a second time.
    assert not [e for e in run.events if isinstance(e, TurnStarted | ToolCallRequested)]
    assert len(run.provider.requests) == 1  # the model was asked only for what came after


@plays
async def test_declining_tells_the_model_and_the_run_goes_on(run: Run, workspace: Path) -> None:
    await run.start(use(write("w1", "a.txt")), mode="ask")
    assert await run.answer(Approval.NO, say("Then I'll leave it.")) == "end_turn"
    assert not (workspace / "a.txt").exists()
    assert "declined" in run.results()["w1"]


@plays
async def test_each_call_of_a_reply_runs_once_across_two_waits(run: Run, workspace: Path) -> None:
    """Finished results are kept, and the calls after the one asked about wait their turn."""
    calls = use(("r1", "Read", {"path": "notes.txt"}), write("w1", "a.txt"), write("w2", "b.txt"))
    await run.start(calls, mode="ask")
    # Read before it stopped: the result is from then, whatever has become of the file.
    (workspace / "notes.txt").write_text("changed since\n")
    assert await run.answer(Approval.ONCE, schedule="nightly") == "waiting"
    assert (workspace / "a.txt").exists() and not (workspace / "b.txt").exists()
    (workspace / "a.txt").write_text("edited by hand\n")
    waiting = run.saved()
    assert waiting is not None and waiting.call_id == "w2"

    assert await run.answer(Approval.ONCE, say("Done.")) == "end_turn"
    assert (workspace / "b.txt").exists()
    assert (workspace / "a.txt").read_text() == "edited by hand\n"  # not written again
    results = [m for m in run.messages() if m.role == "user"][-1].content
    ids = [block.tool_use_id for block in results if isinstance(block, ToolResultBlock)]
    assert ids == ["r1", "w1", "w2"]
    assert "keep" in run.results()["r1"]


@plays
async def test_a_change_is_asked_about_again_when_the_file_has_moved_on(
    run: Run, workspace: Path
) -> None:
    """The person allowed the change they were shown, not whatever it would do by now."""
    await run.start(use(write("w1", "notes.txt")), mode="ask")
    (workspace / "notes.txt").write_text("much more to lose\n")
    asked: list[PermissionRequest] = []

    async def refuse(request: PermissionRequest) -> Approval:
        asked.append(request)
        return Approval.NO

    await run.answer(Approval.ONCE, say("Left it."), approver=refuse)
    assert [r.preview is not None and "-much more to lose" in r.preview for r in asked] == [True]
    assert (workspace / "notes.txt").read_text() == "much more to lose\n"

    # With still nobody there, it waits again, on the change as it is now.
    other = Run(run.config.home, workspace)
    await other.start(use(write("w1", "notes.txt")), mode="ask")
    (workspace / "notes.txt").write_text("and again\n")
    assert await other.answer(Approval.ONCE, schedule="nightly") == "waiting"
    assert (workspace / "notes.txt").read_text() == "and again\n"
    waiting = other.saved()
    assert waiting is not None and waiting.preview is not None
    assert "-and again" in waiting.preview


@plays
async def test_a_rule_added_meanwhile_still_denies_what_was_allowed(
    run: Run, home: Path, workspace: Path
) -> None:
    await run.start(use(write("w1", "a.txt")), mode="ask")
    (home / "policy.toml").write_text('deny = ["Write(a.txt)"]\n')
    await run.answer(Approval.ONCE, say("Not allowed."))
    assert not (workspace / "a.txt").exists()


@plays
async def test_always_lasts_for_the_rest_of_the_run_over_another_wait(
    run: Run, workspace: Path
) -> None:
    await run.start(use(write("w1", "a.txt")), mode="ask")
    again = use(write("w2", "a.txt", "newer\n"))
    other = use(write("w3", "b.txt"))
    assert await run.answer(Approval.ALWAYS, again, other, schedule="nightly") == "waiting"
    assert (workspace / "a.txt").read_text() == "newer\n"  # not asked about again
    assert (
        await run.answer(Approval.ONCE, use(write("w4", "a.txt", "newest\n")), say("Done."))
        == "end_turn"
    )
    assert (workspace / "a.txt").read_text() == "newest\n"


@plays
async def test_an_answer_is_only_for_the_call_it_was_given_to(run: Run, workspace: Path) -> None:
    """Some models number their calls anew in each reply, so the id alone isn't enough."""
    await run.start(use(("call_0", "Bash", {"command": "touch one"})), mode="ask")
    again = use(("call_0", "Bash", {"command": "touch two"}))
    assert await run.answer(Approval.ONCE, again, schedule="nightly") == "waiting"
    assert (workspace / "one").exists() and not (workspace / "two").exists()
    waiting = run.saved()
    assert waiting is not None and waiting.args == {"command": "touch two"}


@plays
async def test_a_changed_file_with_nobody_to_ask_is_refused(run: Run, workspace: Path) -> None:
    await run.start(use(write("w1", "notes.txt")), mode="ask")
    (workspace / "notes.txt").write_text("moved on\n")
    assert await run.answer(Approval.ONCE, say("Left it.")) == "end_turn"
    assert (workspace / "notes.txt").read_text() == "moved on\n"


@plays
async def test_only_one_answer_counts(run: Run, workspace: Path) -> None:
    await run.start(use(write("w1", "a.txt")), mode="ask")
    first, second = run.open(say("First.")), run.open(say("Second."))
    try:
        first.session.take_waiting()
        with pytest.raises(AnsweredElsewhere):
            second.session.take_waiting()
        before = list(second.session.messages)
        with pytest.raises(AnsweredElsewhere):
            await second.session.send("Something else")
        assert second.session.messages == before
    finally:
        await first.close()
        await second.close()


@plays
async def test_an_old_page_cant_answer_a_newer_question(run: Run) -> None:
    await run.start(use(write("w1", "a.txt"), write("w2", "b.txt")), mode="ask")
    old = run.open()
    try:
        assert await run.answer(Approval.ONCE, schedule="nightly") == "waiting"
        with pytest.raises(AnsweredElsewhere):
            old.session.take_waiting()
        waiting = run.saved()
        assert waiting is not None and waiting.call_id == "w2"
    finally:
        await old.close()


@plays
async def test_sending_something_else_leaves_the_call_unrun(run: Run, workspace: Path) -> None:
    await run.start(use(("r1", "Read", {"path": "notes.txt"}), write("w1", "a.txt")), mode="ask")
    opened = run.open(say("Sure."))
    try:
        assert await opened.session.send("Never mind, tell me a joke") == "end_turn"
    finally:
        await opened.close()
    assert run.saved() is None and not (workspace / "a.txt").exists()
    assert "keep" in run.results()["r1"]
    assert "sent something else" in run.results()["w1"]
    # Sent as the model needs it: every call answered, in the message right after it.
    [request] = run.provider.requests
    assert [m.role for m in request[:3]] == ["user", "assistant", "user"]


@plays
async def test_opening_and_closing_leaves_it_waiting_in_its_mode_and_budget(run: Run) -> None:
    run.config = run.config.model_copy(update={"budget": 0.5})
    await run.start(use(write("w1", "a.txt")), mode="read-only")
    assert run.saved() is None  # read-only denies it: there's nothing to ask

    run.id = ""
    await run.start(use(write("w1", "a.txt")), mode="ask")
    run.config = run.config.model_copy(update={"budget": None})
    (run.config.home / "policy.toml").write_text('mode = "auto"\n')
    opened = run.open()
    try:
        assert opened.session.waiting is not None and not opened.repaired
        assert opened.policy.policy.mode == "ask"  # as it was run
        assert opened.budget is not None and opened.budget.dollars == 0.5
    finally:
        await opened.close()
    assert run.saved() is not None


@plays
async def test_a_rewind_ends_the_wait(run: Run) -> None:
    opened = run.open(say("Hello."))
    await opened.session.send("Hi")
    await opened.close()
    await run.start(use(write("w1", "a.txt")), mode="ask")
    assert run.saved() is not None
    opened = run.open(rewind=1)
    try:
        assert opened.session.waiting is None
    finally:
        await opened.close()
    assert run.saved() is None


@plays
async def test_a_subagents_call_is_refused_rather_than_left_waiting(run: Run) -> None:
    task = ("t1", "Task", {"description": "write", "prompt": "Write a.txt"})
    ended = await run.start(
        use(task), use(write("w1", "a.txt")), say("I couldn't."), say("Done."), mode="ask"
    )
    assert ended == "end_turn" and run.saved() is None


@plays
async def test_without_a_schedule_nothing_waits(run: Run) -> None:
    opened = run.open(use(write("w1", "a.txt")), say("OK."), mode="ask")
    try:
        assert await opened.session.send("Tidy up") == "end_turn"
    finally:
        await opened.close()
    assert run.saved() is None


# -- untrusted content is remembered


@plays
async def test_reading_untrusted_content_outlives_the_process(run: Run) -> None:
    """Otherwise a resumed session in auto mode would stop asking about the network."""
    opened = run.open(say("Hi."), say("Hi again."))
    permissions = opened.session.permissions
    assert permissions is not None
    try:
        await opened.session.send("Hello")
        permissions.observe("WebFetch", is_error=False)
        await opened.session.send("Go on")
    finally:
        await opened.close()
    again = run.open()
    try:
        assert again.session.permissions is not None and again.session.permissions.tainted
    finally:
        await again.close()
    forked = await copies.fork(run.config, run.id)
    exported = {
        "events": [{"type": "subagent", "event": {"type": "tool_result", "untrusted": True}}]
    }
    assert copies._untrusted(exported["events"][0])
    store = SessionStore(run.config.home / "sessions.db")
    try:
        assert store.get(forked.info.id).tainted
    finally:
        store.close()


# -- schedules


@pytest.fixture
def said(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The notifications, caught rather than shown."""
    notes: list[tuple[str, str]] = []

    async def notify(title: str, message: str) -> None:
        notes.append((title, message))

    monkeypatch.setattr(schedule_cli, "_notify", notify)
    monkeypatch.setattr(schedule_cli, "_ensure_background", lambda home: None)
    monkeypatch.setattr(schedule_cli, "_stop_background", lambda home: None)
    return notes


class Scheduled:
    """A schedule called nightly whose runs are real `zwans` processes with a scripted model."""

    def __init__(self, tmp_path: Path, home: Path, workspace: Path) -> None:
        self.home, self.workspace, self.tmp_path = home, workspace, tmp_path
        self.runner = CliRunner()
        (tmp_path / "config.toml").touch()
        source = str(Path(__file__).parent.parent / "src")
        self.env = {
            "ZWANS_HOME": str(home),
            "ZWANS_CONFIG": str(tmp_path / "config.toml"),
            "TZ": "UTC",
            "PYTHONPATH": os.pathsep.join([source, os.environ.get("PYTHONPATH", "")]),
        }
        # Stands in for the installed zwans, giving each run the next script.
        self.zwans = tmp_path / "stand_in.py"
        self.zwans.write_text(
            "import pathlib, runpy, sys\n"
            f"script = pathlib.Path({str(tmp_path / 'script.json')!r})\n"
            "if sys.argv[1] in ('run', 'carry-on'):\n"
            "    sys.argv[2:2] = ['--fake-script', str(script)]\n"
            "runpy.run_module('zwans', run_name='__main__')\n"
        )

    def script(self, *responses: ModelResponse) -> None:
        body = [response.model_dump(mode="json") for response in responses]
        (self.tmp_path / "script.json").write_text(json.dumps(body))

    def __call__(self, *args: str, typed: str = "") -> Any:
        return self.runner.invoke(app, ["schedule", *args], env=self.env, input=typed)


@pytest.fixture
def scheduled(
    tmp_path: Path,
    home: Path,
    workspace: Path,
    said: list[tuple[str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> Scheduled:
    s = Scheduled(tmp_path, home, workspace)
    monkeypatch.setattr(schedule_cli, "ZWANS", [sys.executable, str(s.zwans)])

    # In the test's own process, so there's nothing to wait for.
    def foreground(home: Path, item: schedules.Scheduled, zwans: list[str], options: Any) -> None:
        s("run", item.name, *options)

    monkeypatch.setattr(schedule_cli, "start_detached", foreground)
    added = s("add", "0 9 * * *", "Tidy up", "-w", str(workspace), "-n", "nightly")
    assert added.exit_code == 0 and "waits for it" in added.output
    return s


def test_a_scheduled_run_waits_notifies_and_is_answered(
    scheduled: Scheduled, said: list[tuple[str, str]], workspace: Path
) -> None:
    assert "isn't waiting" in scheduled("answer", "nightly").output
    scheduled.script(use(write("w1", "a.txt")))
    ran = scheduled("run", "nightly")
    assert ran.exit_code == EXIT_WAITING, ran.output
    title, message = said.pop()
    assert title == "Zwans: nightly"
    assert message.startswith("Needs your OK. Answer: zwans schedule answer nightly")
    assert "waiting for you since" in scheduled("list").output
    # It's one at a time: the run that waits comes first.
    blocked = scheduled("run", "nightly")
    assert blocked.exit_code == 2 and "waits for your answer first" in blocked.output
    assert "add --yes or --no" in scheduled("answer", "nightly").output  # no terminal here

    scheduled.script(use(write("w2", "b.txt")))
    assert scheduled("answer", "nightly", "--yes").exit_code == 0
    assert (workspace / "a.txt").exists() and not (workspace / "b.txt").exists()
    assert "Needs your OK" in said.pop()[1]  # another call, so it waits again

    scheduled.script(say("All tidy."))
    assert scheduled("answer", "nightly", "--no").exit_code == 0
    assert not (workspace / "b.txt").exists()
    assert said.pop()[1].startswith("Done: Tidy up")
    assert "waiting for you" not in scheduled("list").output


def test_answering_shows_the_change_and_enter_leaves_it(
    scheduled: Scheduled, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduled.script(use(write("w1", "a.txt", "a line of it\n")))
    scheduled("run", "nightly")
    monkeypatch.setattr(schedule_cli, "can_prompt", lambda: True)
    left = scheduled("answer", "nightly", typed="what?\n\n")
    assert "a line of it" in left.output and "Left waiting" in left.output
    assert left.output.count("Allow it?") == 2  # what isn't an answer is asked again
    assert not (workspace / "a.txt").exists()
    scheduled.script(say("Done."))
    assert "going on in the background" in scheduled("answer", "nightly", typed="y\n").output
    assert (workspace / "a.txt").exists()


def test_a_schedule_can_refuse_instead(
    scheduled: Scheduled, said: list[tuple[str, str]], workspace: Path
) -> None:
    scheduled("add", "0 9 * * *", "Go", "-w", str(workspace), "-n", "strict", "--refuse")
    assert "refuses what needs approval" in scheduled("list").output
    scheduled.script(use(write("w1", "a.txt")), say("I wasn't allowed to."))
    assert scheduled("run", "strict").exit_code == 4
    assert said.pop()[1].startswith("Finished, with calls refused: Go")
    assert not (workspace / "a.txt").exists()


def test_due_runs_are_skipped_while_one_waits_with_a_reminder_a_day(
    scheduled: Scheduled, home: Path
) -> None:
    scheduled.script(use(write("w1", "a.txt")))
    scheduled("run", "nightly")
    held = schedules.waiting_run(home, "nightly")
    assert held is not None
    with schedules.locked(home):
        [item] = schedules.load(home)
        item.cron = "0 * * * *"
        schedules.save(home, [item])
    started: list[str] = []
    reminded: list[str] = []
    now = datetime.now(UTC)
    for hour in range(1, 50):  # two days and an hour of an hourly schedule
        notes = schedules.tick(
            home,
            now + timedelta(hours=hour),
            lambda item: started.append(item.name),
            lambda item, waiting: reminded.append(waiting.call_id),
        )
        assert notes == ["nightly: skipped, the last run waits for your answer"]
    assert started == [] and reminded == ["w1", "w1"]

    # Deleting its session ends the wait, and the schedule goes on.
    store = SessionStore(home / "sessions.db")
    store.delete(held[0])
    store.close()
    later = now + timedelta(hours=60)
    assert schedules.tick(home, later, lambda item: started.append(item.name)) == [
        "nightly: started"
    ]
    assert started == ["nightly"]


def test_removing_a_schedule_says_what_still_waits(scheduled: Scheduled) -> None:
    scheduled.script(use(write("w1", "a.txt")))
    scheduled("run", "nightly")
    removed = scheduled("remove", "nightly")
    assert re.search(r"still waits for your answer: zwans --resume \S+", removed.output)


def test_a_late_second_answer_changes_nothing(
    scheduled: Scheduled, home: Path, workspace: Path
) -> None:
    scheduled.script(use(write("w1", "a.txt")))
    scheduled("run", "nightly")
    held = schedules.waiting_run(home, "nightly")
    assert held is not None
    options = ["--session", held[0], "--call", "w1", "--answer"]
    scheduled.script(say("Left it."))
    assert scheduled("run", "nightly", *options, "no").exit_code == 0
    assert scheduled("run", "nightly", *options, "once").exit_code == 2
    assert not (workspace / "a.txt").exists()


def test_resuming_it_in_the_terminal_asks_and_carries_on(
    scheduled: Scheduled, home: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduled.script(use(write("w1", "a.txt", "from the run\n")))
    scheduled("run", "nightly")
    held = schedules.waiting_run(home, "nightly")
    assert held is not None
    scheduled.script(say("Tidied up."))
    script = str(scheduled.tmp_path / "script.json")
    asked: list[str] = []
    answers = iter(["", "y"])

    def answer(text: str) -> str:
        asked.append(text)
        return next(answers)

    monkeypatch.setattr(approval, "_prompt", answer)
    # A terminal to ask in, but not one that the chat's own editor could use.
    monkeypatch.setattr(cli_app, "_chat", lambda *args, **kwargs: 0)
    monkeypatch.setattr(cli_app, "can_prompt", lambda: True)
    args = ["--resume", held[0], "--fake-script", script]
    runner = CliRunner()
    left = runner.invoke(app, args, env=scheduled.env)
    assert "Left waiting" in left.output and not (workspace / "a.txt").exists()
    done = runner.invoke(app, args, env=scheduled.env)
    assert "stopped on" in done.output and "from the run" in done.output
    assert "Tidied up." in done.output and (workspace / "a.txt").exists()
    assert len(asked) == 2


@plays
async def test_cancelling_after_the_answer_keeps_a_conversation_the_api_accepts(run: Run) -> None:
    await run.start(use(("b1", "Bash", {"command": "touch began; sleep 30"})), mode="ask")
    if os.name == "nt":
        pytest.skip("the command is a Unix one")
    opened = run.open()
    try:
        waiting = opened.session.take_waiting()
        turn = asyncio.create_task(opened.session.carry_on(waiting, Approval.ONCE))
        await asyncio.sleep(0.5)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
    finally:
        await opened.close()
    assert list(run.results()) == ["b1"] and run.saved() is None


def test_events_say_what_is_asked_and_then_that_it_goes_on(run: Run) -> None:
    async def play() -> tuple[list[str], list[str]]:
        await run.start(use(write("w1", "a.txt")), mode="ask")
        first: list[str] = [e.type for e in run.events]
        await run.answer(Approval.ONCE, say("Done."))
        return first, [e.type for e in run.events]

    first, then = asyncio.run(play())
    assert first[-3:] == ["tool_call_requested", "permission_requested", "turn_ended"]
    assert then[:3] == ["turn_resumed", "permission_resolved", "tool_result"]
    assert then[-1] == "turn_ended"
