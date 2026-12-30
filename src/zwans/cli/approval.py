"""Asks the user in the terminal before a tool call the policy wants approved."""

import signal
import sys
from collections.abc import Sequence
from pathlib import Path

import typer

from zwans.cli.diffs import show_change
from zwans.cli.render import summarize
from zwans.cli.terminal_text import printable
from zwans.executor.shutdown import reading_input
from zwans.policy.engine import Approval, PermissionRequest
from zwans.policy.rules import (
    Decision,
    LoadedPolicy,
    hook_scripts,
    load_policy,
    read_policy_file,
    trust,
)
from zwans.policy.rules import Mode as PolicyMode
from zwans.waiting import Waiting

ANSWERS = {
    "y": Approval.ONCE,
    "yes": Approval.ONCE,
    "a": Approval.ALWAYS,
    "always": Approval.ALWAYS,
}


def can_prompt() -> bool:
    """Whether someone is there to answer. On Windows, NUL (as a scheduled run's input is)
    calls itself a terminal too, so there the console is asked."""
    if not sys.stdin.isatty():
        return False
    if sys.platform == "win32":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        try:
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        except (OSError, ValueError):
            return False
        mode = wintypes.DWORD()
        get_mode = ctypes.windll.kernel32.GetConsoleMode
        return bool(get_mode(wintypes.HANDLE(handle), ctypes.byref(mode)))
    return True


async def terminal_approver(request: PermissionRequest) -> Approval:
    typer.secho(f"  ? {printable(request.reason)}", fg="yellow")
    # What the call would do: a file tool's diff, or a long command in full.
    show_change(request.tool, request.args, request.preview)
    if not request.rules:  # "always" couldn't take effect, as after untrusted content
        answer = _prompt("  Allow it? [y]es / [N]o: ")
        return Approval.ONCE if answer.strip().lower() in ("y", "yes") else Approval.NO
    always = printable(", ".join(_cut(rule) for rule in request.rules))
    answer = _prompt(f"  Allow it? [y]es / [a]lways ({always}) / [N]o: ")
    return ANSWERS.get(answer.strip().lower(), Approval.NO)


def ask_waiting(waiting: Waiting) -> Approval | None:
    """Ask about the call a run with nobody there stopped at. None leaves it waiting."""
    call = summarize(waiting.tool, waiting.args)
    typer.secho(f"  ? {printable(waiting.reason)}", fg="yellow")
    typer.echo(printable(f"    {waiting.tool} {call}".rstrip()))
    show_change(waiting.tool, waiting.args, waiting.preview)
    always = printable(", ".join(_cut(rule) for rule in waiting.rules))
    answers = {**ANSWERS, "n": Approval.NO, "no": Approval.NO}
    if not waiting.rules:
        answers = {key: value for key, value in answers.items() if value != Approval.ALWAYS}
    choice = f" / [a]lways ({always})" if waiting.rules else ""
    while True:
        answer = _prompt(f"  Allow it? [y]es{choice} / [n]o, or Enter to leave it waiting: ")
        said = answer.strip().lower()
        if not said or said in answers:
            return answers.get(said)


def terminal_question(question: str, options: Sequence[str]) -> str | None:
    """Put the model's question to the person in the terminal. A number picks an option,
    anything else is the answer, and nothing at all is no answer."""
    typer.secho(f"  ? {printable(question)}", fg="yellow")
    for number, option in enumerate(options, 1):
        typer.echo(f"    {number}. {printable(option)}")
    hint = f"  Answer (1-{len(options)}, or your own words): " if options else "  Answer: "
    answer = _prompt(hint).strip()
    if answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1]
    return answer or None


def _cut(text: str, limit: int = 80) -> str:
    first, newline, _ = text.partition("\n")
    return first[:limit] + " ..." if len(first) > limit or newline else first


def loosening(path: Path) -> list[str]:
    """What a workspace's policy file would do that isn't done until the person trusts it, a
    line for each."""
    file = read_policy_file(path)
    assert file is not None
    found = [f"allow {rule}" for rule in file.allow]
    if file.mode == "auto":
        found.append('mode "auto"')
    if file.after_untrusted is not None:
        for name in ("network", "write"):
            if getattr(file.after_untrusted, name) == Decision.ALLOW:
                found.append(f"{name} allowed after untrusted content")
    found.extend(f"run the {hook.event} hook `{hook.command}`" for hook in file.hooks)
    return found


def trusted_scripts(path: Path) -> list[str]:
    """The scripts its hooks run, which trusting the file trusts too, as they are now."""
    root = path.resolve().parent.parent
    return [script.relative_to(root).as_posix() for script in hook_scripts(path)]


def load_with_trust(workspace: Path, home: Path, mode: PolicyMode | None) -> LoadedPolicy:
    """Load the policy. A workspace policy that loosens the rules or runs hooks is used in full
    only once the user trusts it; when nobody can answer, those parts are left out."""
    loaded = load_policy(workspace, home, mode)
    if loaded.untrusted is None:
        return loaded
    path = loaded.untrusted
    typer.secho(f"{path} came with this workspace and would:", fg="yellow")
    for item in loosening(path):  # from a file that came with the workspace, so possibly hostile
        typer.secho(f"  {printable(item)}", fg="yellow")
    if scripts := trusted_scripts(path):
        typer.secho(
            f"Trusting it also trusts the scripts its hooks run, as they are now: "
            f"{printable(', '.join(scripts))}",
            fg="yellow",
        )
    if can_prompt() and _prompt("Trust this file? [y/N]: ").strip().lower() in ("y", "yes"):
        trust(path, home)
        return load_policy(workspace, home, mode)
    typer.secho("Ignoring those parts; its deny and ask rules still apply.", fg="yellow")
    return loaded


def load_unasked(workspace: Path, home: Path, mode: PolicyMode | None) -> LoadedPolicy:
    """Load the policy for a run that asks nothing: what a workspace's file would loosen is
    left out unless it's trusted already."""
    loaded = load_policy(workspace, home, mode)
    if loaded.untrusted is not None:
        note = f"Ignoring what {loaded.untrusted} would allow: nobody has trusted it."
        typer.secho(printable(note), fg="yellow", err=True)
    return loaded


def _prompt(text: str) -> str:
    """Read a line. Ctrl+C or end of input counts as no.

    The event loop's own Ctrl+C handler would only cancel the turn after the next Enter, so
    the default one is put back while waiting for an answer. SIGTERM and SIGHUP likewise stop
    the wait at once rather than after an answer.
    """
    _discard_typeahead()
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with reading_input():
            return input(text)
    except (EOFError, KeyboardInterrupt):
        typer.echo()
        return ""
    finally:
        signal.signal(signal.SIGINT, previous)


def _discard_typeahead() -> None:
    """Drop what was typed while the turn ran, as sudo does, so a stray line can't answer the
    question (and a stray "y" can't allow a call the user never saw)."""
    if not sys.stdin.isatty():
        return
    try:
        if sys.platform == "win32":
            import msvcrt

            while msvcrt.kbhit():
                msvcrt.getwch()
        else:
            import termios

            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except (OSError, ValueError):
        pass  # not a real terminal after all; nothing to drop


def prompt_line(text: str) -> str:
    """Ask a question on the terminal and return the answer, stripped."""
    return _prompt(text).strip()
