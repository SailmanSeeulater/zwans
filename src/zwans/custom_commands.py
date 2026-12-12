"""Your own slash commands, from Markdown files: `~/.zwans/commands/<name>.md` works in every
project, and `<project>/.zwans/commands/<name>.md` in that one, winning over yours of the
same name. Typing /<name> sends the file's text as the message, with what follows the name
put in for $ARGUMENTS ($1, $2... for its words).

A file can start with a header between `---` lines:

    ---
    description: Fix what the linter reports
    args: [path]
    loop: ruff check .
    rounds: 6
    ---
    Fix everything `ruff check $ARGUMENTS` reports, without changing behaviour.

With `loop`, the command runs as /loop does: Zwans runs the check after each turn and sends
what fails until it passes. `fresh: true` with it runs as /loop fresh does, each round
starting with a clean conversation.

Three more keys say how its turn runs (command_runs.py):

    agent: reviewer           its turn runs as that agent type, as after /agent reviewer
    model: claude-haiku-5-5   its turn runs on that model
    subagent: true            a subagent does it, through the Task tool, and its report
                              goes to the model with your next message

The session goes back to its own agent and model when the turn ends.

A line of the text can include a command's output, as OpenCode's commands do: !`git diff
--stat` is replaced with what `git diff --stat` printed, run in the workspace when the
command is used, before anything is sent. $ARGUMENTS and $1..$9 inside one are put in
quoted for the shell, so what you type is an argument, never more commands.

A check, and a command in the text, in a project's file came with the folder, so they only
run once you've trusted that file as it is now, as with a project's policy hooks; your own
files in ~/.zwans/commands need no trusting. They run as you asked for them, not as the
model's calls, so the permissions don't judge them.

A few come with Zwans, such as /init, which has the model write the project's AGENTS.md.
A file of yours or the project's with the same name replaces one.

Skills (ext/skills.py) are commands too: /debug <task> sends the debug skill's instructions
with the task, for a model that wouldn't load the skill itself. A command file of the same
name wins over a skill.
"""

import re
import shlex
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from zwans.executor.base import Executor
from zwans.ext.skills import FILE_NAME, Skill, find_skills, skill_folders
from zwans.looping import DEFAULT_ROUNDS, MOST_ROUNDS, LoopSpec
from zwans.policy.rules import is_trusted, trust

FOLDER = "commands"
NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
MOST_BYTES = 64_000  # a prompt, not a document
KEYS = {
    "description",
    "args",
    "argument-hint",
    "loop",
    "rounds",
    "fresh",
    "agent",
    "model",
    "subagent",
}
YES, NO = {"true", "yes"}, {"false", "no", ""}
SHELL = re.compile(r"!`([^`\n]+)`")  # a command whose output goes in the text
SHELL_TIMEOUT = 60  # seconds one may take
MOST_SHELL_CHARS = 20_000  # of one's output
# Zwans's own commands, in the terminal or the web UI: a file can't take their names.
RESERVED = frozenset(
    {"help", "clear", "undo", "redo", "rewind", "fork", "compact", "model", "cost", "budget"}
    | {"loop", "resume", "exit", "quit", "replay", "plan", "go", "agent"}
)

type Scope = Literal["project", "user", "zwans"]

INIT = """\
Write AGENTS.md at the root of this project: the standing instructions a coding agent, or a \
new contributor, needs to work here. If AGENTS.md, CLAUDE.md or ZWANS.md is there already, \
improve that file instead of starting another.

Look first, don't guess: read the README, the build and package files (pyproject.toml, \
package.json, Cargo.toml, go.mod, Makefile, the CI workflows) and a few typical source and \
test files.

Then write, in short sections:
- how to set up, build, run all the tests and a single test, lint and type-check, as exact \
commands;
- how the code is laid out: the main folders and what lives in each;
- the conventions a newcomer would get wrong: naming, error handling, test style, comments, \
anything a linter doesn't enforce;
- what not to change or commit (generated files, vendored code, secrets), if anything.

Keep it under 150 lines, and specific to this project: no general advice. Write only what you \
checked in the code.

$ARGUMENTS"""


@dataclass(frozen=True)
class CustomCommand:
    name: str
    path: Path
    scope: Scope
    body: str
    description: str = ""
    args: str = ""  # how to use it, as "[path]"
    check: str = ""  # with one, it loops until the check passes
    rounds: int = DEFAULT_ROUNDS
    fresh: bool = False  # each round of its loop starts with a clean conversation
    agent: str = ""  # the agent type its turn runs as
    model: str = ""  # the model its turn runs on
    subagent: bool = False  # a subagent does it, and reports back

    @property
    def shell(self) -> tuple[str, ...]:
        """The commands in its text whose output goes in their place, as written."""
        return tuple(match.group(1).strip() for match in SHELL.finditer(self.body))

    @property
    def runs(self) -> str:
        """What it runs, for the question that asks to trust it."""
        parts = [f"`{line}` before sending" for line in self.shell]
        if self.check:
            parts.append(f"`{self.check}` after each turn")
        return " and ".join(parts)

    def needs_trust(self, home: Path) -> bool:
        """A project's command that runs something (a check, or a command in its text),
        which nobody has trusted as it is now."""
        runs = bool(self.check) or bool(self.shell)
        return self.scope == "project" and runs and not is_trusted(self.path, home)

    def trust(self, home: Path) -> None:
        trust(self.path, home)

    def as_json(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "args": self.args,
            "scope": self.scope,
            "check": self.check,
            "shell": list(self.shell),
            "agent": self.agent,
            "model": self.model,
            "subagent": self.subagent,
        }


def parse(path: Path, scope: Scope) -> CustomCommand:
    """The command in `path`. Raises ValueError saying what's wrong with it."""
    name = path.stem.lower()
    if not NAME.match(name):
        raise ValueError(
            f"{path.name}: a command's name is lowercase letters, digits and dashes, "
            "starting with a letter"
        )
    raw = path.read_bytes()
    if len(raw) > MOST_BYTES:
        raise ValueError(f"{path.name} is over {MOST_BYTES // 1000} KB, too long for a prompt")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{path.name} isn't UTF-8 text") from exc
    header, body = _split(text)
    fields: dict[str, str] = {}
    for number, line in enumerate(header, start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, colon, value = line.partition(":")
        key = key.strip().lower()
        if not colon or key not in KEYS:
            raise ValueError(
                f"{path.name}, line {number}: the header takes {', '.join(sorted(KEYS))}"
            )
        fields[key] = value.strip().strip("\"'")
    body = body.strip()
    if not body:
        raise ValueError(f"{path.name} has no prompt after its header")
    rounds = DEFAULT_ROUNDS
    if "rounds" in fields:
        if not fields["rounds"].isdigit() or not 1 <= int(fields["rounds"]) <= MOST_ROUNDS:
            raise ValueError(f"{path.name}: rounds is a number from 1 to {MOST_ROUNDS}")
        rounds = int(fields["rounds"])
    subagent = fields.get("subagent", "false").lower()
    if subagent not in YES | NO:
        raise ValueError(f"{path.name}: subagent is true or false")
    if subagent in YES and "loop" in fields:
        raise ValueError(f"{path.name}: a command loops or runs as a subagent, not both")
    fresh = fields.get("fresh", "false").lower()
    if fresh not in YES | NO:
        raise ValueError(f"{path.name}: fresh is true or false")
    if fresh in YES and "loop" not in fields:
        raise ValueError(f"{path.name}: fresh goes with loop, whose rounds it starts afresh")
    description = fields.get("description") or _first_line(body)
    return CustomCommand(
        name=name,
        path=path,
        scope=scope,
        body=body,
        description=description,
        args=fields.get("args") or fields.get("argument-hint", ""),
        check=fields.get("loop", ""),
        rounds=rounds,
        fresh=fresh in YES,
        agent=fields.get("agent", ""),
        model=fields.get("model", ""),
        subagent=subagent in YES,
    )


def _split(text: str) -> tuple[list[str], str]:
    lines = text.lstrip("﻿").split("\n")
    if not lines or lines[0].strip() != "---":
        return [], text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return lines[1:index], "\n".join(lines[index + 1 :])
    return [], text  # no closing line: it's all prompt


def _first_line(body: str) -> str:
    line = body.strip().split("\n", 1)[0].lstrip("# ").strip()
    return line if len(line) <= 70 else line[:69].rstrip() + "…"


def builtin() -> list[CustomCommand]:
    """The commands that come with Zwans."""
    return [
        CustomCommand(
            name="init",
            path=Path(__file__),
            scope="zwans",
            body=INIT,
            description="Write AGENTS.md for this project: its commands, layout and conventions",
            args="[what else to cover]",
        )
    ]


def load(
    workspace: Path | None, home: Path, reserved: Iterable[str] = (), builtin_skills: bool = True
) -> tuple[dict[str, CustomCommand], list[str]]:
    """Your commands and the project's, by name, with the project's winning, then the skills
    no command has taken; and what's wrong with any file that couldn't be used. A name Zwans
    already has stays Zwans's. A chat (no workspace) has no skills."""
    taken = set(reserved) | RESERVED
    found: dict[str, CustomCommand] = {}
    if workspace is not None:  # a chat has no project to write instructions for
        found = {command.name: command for command in builtin() if command.name not in taken}
    problems: list[str] = []
    folders: list[tuple[Path, Scope]] = [(home / FOLDER, "user")]
    if workspace is not None:
        folders.append((workspace / ".zwans" / FOLDER, "project"))
    for folder, scope in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            try:
                command = parse(path, scope)
            except (ValueError, OSError) as exc:
                problems.append(str(exc))
                continue
            if command.name in taken:
                problems.append(f"{path.name}: /{command.name} is one of Zwans's own commands")
                continue
            found[command.name] = command
    if workspace is not None:
        for skill in find_skills(skill_folders(workspace, home, builtin_skills)):
            name = skill.name.lower()
            if name not in found and name not in taken and NAME.match(name):
                found[name] = _skill_command(name, skill, workspace)
    return found, problems


def _skill_command(name: str, skill: Skill, workspace: Path) -> CustomCommand:
    """/<skill> <task>: the skill's instructions, then the task (or where $ARGUMENTS says)."""
    try:
        instructions = skill.instructions()
    except (OSError, UnicodeDecodeError):
        instructions = f"Load it with the Skill tool (name {skill.name!r})."
    in_project = skill.folder.is_relative_to(workspace.resolve())
    description = skill.description
    if len(description) > 70:
        description = description[:69].rstrip() + "…"
    return CustomCommand(
        name=name,
        path=skill.folder / FILE_NAME,
        scope="project" if in_project else "user",
        body=f"Use the {skill.name} skill for this. Its instructions:\n\n{instructions}",
        description=description,
        args="[task]",
    )


def expand(command: CustomCommand, argument: str) -> str:
    """The message for /<name> <argument>: $ARGUMENTS and $1..$9 filled in, or the argument
    added after the text when the file has neither. Commands in the text stay as written:
    `expand_running` runs them."""
    body = _fill(command.body, argument)
    if not _takes_arguments(command.body) and argument:
        body = f"{body}\n\n{argument}"
    return body


async def expand_running(command: CustomCommand, argument: str, executor: Executor) -> str:
    """`expand`, with each !`command` in the text run and replaced by what it printed."""
    lines: list[str] = []

    def hold(match: re.Match[str]) -> str:
        lines.append(_fill(match.group(1).strip(), argument, quote=True))
        return f"\x00{len(lines) - 1}\x00"

    held = replace(command, body=SHELL.sub(hold, command.body))
    text = _fill(held.body, argument)
    if not _takes_arguments(command.body) and argument:
        text = f"{text}\n\n{argument}"
    for index, line in enumerate(lines):
        result = await executor.run_shell(line, SHELL_TIMEOUT)
        output = result.output.strip()
        if len(output) > MOST_SHELL_CHARS:
            output = output[:MOST_SHELL_CHARS] + "\n[... the rest was cut]"
        if result.timed_out:
            output += f"\n[`{line}` was stopped after {SHELL_TIMEOUT}s]"
        elif result.exit_code:
            output += f"\n[`{line}` exited with code {result.exit_code}]"
        text = text.replace(f"\x00{index}\x00", output)
    return text


def _takes_arguments(body: str) -> bool:
    return "$ARGUMENTS" in body or re.search(r"\$[1-9]", body) is not None


def _fill(text: str, argument: str, quote: bool = False) -> str:
    """$ARGUMENTS and $1..$9 put in, quoted for the shell when `quote`."""
    try:
        words = shlex.split(argument)
    except ValueError:
        words = argument.split()
    shown = shlex.quote if quote else str
    text = text.replace("$ARGUMENTS", shown(argument))
    return re.sub(r"\$([1-9])", lambda m: shown(_word(words, int(m.group(1)))), text)


def _word(words: list[str], number: int) -> str:
    return words[number - 1] if number <= len(words) else ""


def loop_spec(command: CustomCommand, task: str) -> LoopSpec:
    """How /<name> loops, given its message as expanded."""
    return LoopSpec(check=command.check, task=task, rounds=command.rounds, fresh=command.fresh)
