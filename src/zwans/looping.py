"""/loop until: keep working on a task until a check passes.

Zwans runs the check (a command the person gives, such as `pytest -q`) itself, not the
model: first to see where things stand, then after each turn. While it fails, its output
goes back to the model as the next turn's prompt. The loop ends when the check passes,
after `rounds` turns, or when a turn stops early: interrupted, out of budget, or on an
error. Each round is an ordinary turn, so it can be steered, undone and is counted in what
the session cost.

/loop fresh does the same with a clean conversation for every round, as DeepSeek Harness's
"Ralph" loop does. Sending each failure back into one conversation fills it up on a long
task, and then compaction thrashes (docs/findings.md, "2. Compaction"). A fresh round is a
new agent, on the session's own model, tools, permissions and hooks (stop hooks included:
it does the session's main work, not a subagent's legwork). It is given only the task, the
check's failing output, which round it is, and the previous round's report, bounded to its
head and tail; the workspace's files are its memory of what earlier rounds did. Its own
messages stay out of the session's conversation, which gets only a short record of each
round: a line saying what it was asked, and its report. Each round is still a turn of the
session, numbered and checkpointed, so its events show as a turn's do and /undo takes back
one round at a time. How the loop ended is said with the next message the person sends.
"""

import asyncio
import shlex
from dataclasses import dataclass

from zwans.context.compaction import Compactor
from zwans.events import Error, LoopChecked, LoopEnded, TurnEnded
from zwans.executor.base import CommandResult, Executor
from zwans.loop import run_turn
from zwans.messages import Message, TextBlock
from zwans.session import Session

DEFAULT_ROUNDS = 5
MOST_ROUNDS = 25
CHECK_TIMEOUT = 600.0  # seconds a check may take
OUTPUT_CHARS = 4_000  # of a failing check's output, its end, sent to the model
REPORT_CHARS = 4_000  # of a fresh round's report, passed to the next round
RECORD_CHARS = 1_500  # of a fresh round's report and task, kept in the session's conversation
USAGE = (
    'Usage: /loop [rounds] [fresh] until <check>, or /loop [rounds] [fresh] until "<check>" '
    '<task>. For example: /loop until pytest -q, or /loop 8 fresh until "npm test" fix the '
    "date parsing."
)
STOPPED = {"interrupted": "stopped", "budget": "budget", "error": "error", "refusal": "error"}

FRESH_NOTE = (
    "You start with no memory of earlier rounds: each round is a new agent. Whatever they "
    "changed is in the workspace, so look there rather than assume."
)
REPORT_ASKED = (
    "End with a short report for the next round, which will know only what you write: what "
    "you tried, what you found, what still fails, and what you would try next."
)


@dataclass(frozen=True)
class LoopSpec:
    check: str
    task: str = ""
    rounds: int = DEFAULT_ROUNDS
    fresh: bool = False  # every round starts with a clean conversation


def parse_loop(argument: str) -> LoopSpec:
    """What follows /loop. Raises ValueError, with USAGE, when it can't be read."""
    words = argument.strip().split(maxsplit=1)
    rounds = DEFAULT_ROUNDS
    if words and words[0].isdigit():
        rounds = int(words[0])
        argument = words[1] if len(words) > 1 else ""
        if not 1 <= rounds <= MOST_ROUNDS:
            raise ValueError(f"Rounds go from 1 to {MOST_ROUNDS}.")
    head, _, rest = argument.strip().partition(" ")
    fresh = head == "fresh"  # only right before `until`: elsewhere it's the check's or task's
    if fresh:
        head, _, rest = rest.strip().partition(" ")
    if head != "until" or not rest.strip():
        raise ValueError(USAGE)
    rest = rest.strip()
    if rest[0] in "\"'":
        try:
            lexer = shlex.shlex(rest, posix=True)
            lexer.whitespace_split = True
            check = next(iter(lexer))
        except (ValueError, StopIteration) as exc:
            raise ValueError(USAGE) from exc
        quote = rest[0]
        end = rest.index(quote, 1) + 1
        return LoopSpec(check=check, task=rest[end:].strip(), rounds=rounds, fresh=fresh)
    return LoopSpec(check=rest, rounds=rounds, fresh=fresh)


def describe(spec: LoopSpec) -> str:
    """The line saying a loop has started."""
    if spec.fresh:
        return (
            f"Looping until `{spec.check}` passes, for at most {spec.rounds} rounds, each "
            "starting with a clean conversation."
        )
    return f"Looping until `{spec.check}` passes, for at most {spec.rounds} turns."


def _tail(output: str) -> str:
    text = output.strip()
    return text if len(text) <= OUTPUT_CHARS else "…" + text[-OUTPUT_CHARS:]


def _shown(output: str) -> str:
    """A check's output for the model: its end in a code block, or a note there was none."""
    text = _tail(output)
    return f"```\n{text}\n```" if text else "It printed nothing."


def _failed(result: CommandResult) -> str:
    if result.timed_out:
        return f"timed out after {CHECK_TIMEOUT:.0f}s"
    return f"exit code {result.exit_code}"


def _bounded(text: str, chars: int) -> str:
    """`text` cut to about `chars`: its head and, three times as long, its tail, since a
    report ends with what still fails and what to try next."""
    text = text.strip()
    if len(text) <= chars:
        return text
    head = chars // 4
    return f"{text[:head].rstrip()}\n[…]\n{text[-(chars - head) :].lstrip()}"


def first_prompt(spec: LoopSpec, result: CommandResult) -> str:
    task = spec.task or f"Make `{spec.check}` pass."
    return (
        f"{task}\n\nI'm running `{spec.check}` after each of your turns and sending you what "
        f"fails, until it passes (at most {spec.rounds} turns). It fails now "
        f"({_failed(result)}). {_shown(result.output)}"
    )


def again_prompt(spec: LoopSpec, result: CommandResult, round_: int) -> str:
    return (
        f"`{spec.check}` still fails ({_failed(result)}), after turn {round_} of "
        f"{spec.rounds}. {_shown(result.output)}\n\nKeep going."
    )


def fresh_prompt(spec: LoopSpec, result: CommandResult, round_: int, report: str) -> str:
    """What a fresh round's agent is sent, the whole of what it knows at the start."""
    task = spec.task or f"Make `{spec.check}` pass."
    parts = [
        task,
        f"This is round {round_} of at most {spec.rounds}. I run `{spec.check}` after each "
        f"round, and stop once it passes. {FRESH_NOTE}",
        f"`{spec.check}` fails now ({_failed(result)}). {_shown(result.output)}",
    ]
    if report:
        parts.append(f"The previous round's report:\n\n{_bounded(report, REPORT_CHARS)}")
    parts.append(REPORT_ASKED)
    return "\n\n".join(parts)


def _record(spec: LoopSpec, result: CommandResult, round_: int) -> str:
    """What the session's conversation keeps of a fresh round's prompt."""
    said = f"/loop fresh, round {round_} of {spec.rounds}. `{spec.check}` failed "
    said += f"({_failed(result)})."
    if round_ == 1:
        task = _bounded(spec.task, RECORD_CHARS) or f"Make `{spec.check}` pass."
        said += f" A fresh agent was asked:\n\n{task}"
    return f"{said}\n\n(It worked in a conversation of its own; its report follows.)"


def _report(messages: list[Message], stop_reason: str, problems: list[str]) -> str:
    """A round's report: its agent's last message, with why it stopped if it didn't finish."""
    last = messages[-1] if messages[-1].role == "assistant" else None
    text = "".join(b.text for b in last.content if isinstance(b, TextBlock)) if last else ""
    text = text.strip()
    if stop_reason == "end_turn" and text:
        return text
    note = f"The round stopped before finishing ({'; '.join(problems) or stop_reason})."
    return f"{note} Its last message:\n\n{text}" if text else note


def _compactor(session: Session) -> Compactor | None:
    """A compactor of the session's settings for one round, so a round that fills its own
    context can still compact, without touching what the session's has counted."""
    mine = session.compactor
    if mine is None:
        return None
    fresh = Compactor(mine.provider, mine.configured, mine.keep_messages, mine.summarizer)
    fresh.overhead = mine.overhead
    return fresh


async def fresh_round(
    session: Session, spec: LoopSpec, result: CommandResult, round_: int, report: str
) -> tuple[str, str]:
    """Run one round of /loop fresh as a turn of the session, with a conversation of its
    own. Returns why it ended, as Session.send does, and its report."""
    session.turn += 1
    async with session.recorded():
        return await _fresh_round(session, spec, result, round_, report)


async def _fresh_round(
    session: Session, spec: LoopSpec, result: CommandResult, round_: int, report: str
) -> tuple[str, str]:
    turn = session.turn
    prompt = fresh_prompt(spec, result, round_, report)
    messages = [Message(role="user", content=[TextBlock(text=prompt)], turn=turn)]
    asked = _record(spec, result, round_)
    session.messages.append(Message(role="user", content=[TextBlock(text=asked)], turn=turn))
    stop_reason: str | None = None
    ended: TurnEnded | None = None
    problems: list[str] = []

    def answer(why: str) -> str:
        # The record's answer, so the session's conversation alternates as the API requires.
        said = _report(messages, why, problems)
        reply = Message(
            role="assistant", content=[TextBlock(text=_bounded(said, RECORD_CHARS))], turn=turn
        )
        session.messages.append(reply)
        return said

    turn_events = run_turn(
        session.provider,
        session.tools,
        messages,
        session.ctx,
        system=session.system,
        max_steps=session.max_steps,
        compactor=_compactor(session),
        permissions=session.permissions,
        hooks=session.hooks,
        follow_through=session.follow_through() if session.follow_through else 0,
        steer=session._take_steering,
        limit=session.limit,
        repeat_limit=session.repeat_limit,
        servers=session.servers,
    )
    try:
        async for event in turn_events:
            if isinstance(event, TurnEnded):
                stop_reason, ended = event.stop_reason, event
                continue  # said once the record is complete
            if isinstance(event, Error):
                problems.append(event.message)
            session.emit(event)
    except asyncio.CancelledError:  # Ctrl+C, or Stop
        answer("interrupted")
        try:
            await session.stop_recording()
        finally:
            session.emit(TurnEnded(stop_reason="interrupted"))
        raise
    said = answer(stop_reason or "error")
    await session.stop_recording()
    session.emit(ended or TurnEnded(stop_reason="error"))
    return stop_reason or "error", said


async def run_loop(session: Session, executor: Executor, spec: LoopSpec) -> str:
    """Run the loop. Returns why it ended: "passed", "rounds", "stopped", "budget" or
    "error". Cancelling it (Ctrl+C, or Stop) ends it as "stopped", then re-raises."""

    async def check(round_: int) -> CommandResult:
        result = await executor.run_shell(spec.check, CHECK_TIMEOUT)
        session.emit(
            LoopChecked(
                check=spec.check,
                round=round_,
                rounds=spec.rounds,
                passed=result.exit_code == 0 and not result.timed_out,
                exit_code=result.exit_code,
                output=_tail(result.output),
                fresh=spec.fresh,
            )
        )
        return result

    rounds_run = 0

    def end(reason: str, detail: str) -> str:
        session.emit(LoopEnded(reason=reason, detail=detail, check=spec.check, fresh=spec.fresh))
        if spec.fresh and rounds_run:
            # The rounds' own conversations are gone, so the model hears how it ended.
            session.reports.append(f"[The /loop fresh ended: {detail}]")
        return reason

    turns = "rounds" if spec.fresh else "turns"
    try:
        result = await check(0)
        if result.exit_code == 0 and not result.timed_out:
            return end("passed", f"`{spec.check}` already passes, so nothing was sent.")
        report = ""
        for round_ in range(1, spec.rounds + 1):
            rounds_run = round_
            if spec.fresh:
                stop_reason, report = await fresh_round(session, spec, result, round_, report)
            else:
                prompt = (
                    first_prompt(spec, result)
                    if round_ == 1
                    else again_prompt(spec, result, round_ - 1)
                )
                stop_reason = await session.send(prompt)
            if stop_reason in STOPPED:
                what = "round" if spec.fresh else "turn"
                return end(STOPPED[stop_reason], f"The {what} ended early ({stop_reason}).")
            result = await check(round_)
            if result.exit_code == 0 and not result.timed_out:
                done = turns if round_ > 1 else turns[:-1]
                return end("passed", f"`{spec.check}` passes, after {round_} {done}.")
        return end("rounds", f"`{spec.check}` still fails after {spec.rounds} {turns}.")
    except asyncio.CancelledError:
        end("stopped", "Stopped.")
        raise
