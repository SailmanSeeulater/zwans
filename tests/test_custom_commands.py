import asyncio
from pathlib import Path

import pytest
from helpers import needs_bash

from zwans.custom_commands import expand, expand_running, load, parse
from zwans.executor.local import LocalExecutor


def write(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text)
    return path


def test_a_file_with_a_header_becomes_a_command(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "fix-lint.md",
        "---\ndescription: Fix the lint\nargs: [path]\nloop: ruff check .\nrounds: 6\n---\n"
        "Fix what `ruff check $ARGUMENTS` reports.\n",
    )

    command = parse(path, "project")

    assert command.name == "fix-lint" and command.description == "Fix the lint"
    assert command.args == "[path]" and command.check == "ruff check ." and command.rounds == 6
    assert command.body == "Fix what `ruff check $ARGUMENTS` reports."


def test_without_a_header_the_first_line_describes_it(tmp_path: Path) -> None:
    command = parse(write(tmp_path, "explain.md", "# Explain this code\n\nIn plain words."), "user")

    assert command.description == "Explain this code" and command.check == ""


@pytest.mark.parametrize(
    ("name", "text", "why"),
    [
        ("Bad Name.md", "hi", "lowercase letters"),
        ("empty.md", "---\ndescription: x\n---\n\n", "no prompt"),
        ("odd.md", "---\nmodel: opus\n---\nhi", "the header takes"),
        ("many.md", "---\nrounds: 99\n---\nhi", "rounds is a number"),
    ],
)
def test_a_broken_file_says_what_is_wrong(tmp_path: Path, name: str, text: str, why: str) -> None:
    with pytest.raises(ValueError, match=why):
        parse(write(tmp_path, name, text), "user")


def test_arguments_fill_the_placeholders_or_follow_the_text(tmp_path: Path) -> None:
    whole = parse(write(tmp_path, "a.md", "Review $ARGUMENTS carefully."), "user")
    words = parse(write(tmp_path, "b.md", "Move $1 to $2."), "user")
    plain = parse(write(tmp_path, "c.md", "Write tests."), "user")

    assert expand(whole, "src/app.py") == "Review src/app.py carefully."
    assert expand(words, '"old name.py" new.py') == "Move old name.py to new.py."
    assert expand(words, "only") == "Move only to ."
    assert expand(plain, "for the parser") == "Write tests.\n\nfor the parser"
    assert expand(plain, "") == "Write tests."


def test_the_project_wins_and_zwans_keeps_its_own_names(tmp_path: Path) -> None:
    home, workspace = tmp_path / "home", tmp_path / "work"
    write(home / "commands", "review.md", "Mine.")
    write(home / "commands", "notes.md", "Notes.")
    write(workspace / ".zwans" / "commands", "review.md", "The project's.")
    write(workspace / ".zwans" / "commands", "loop.md", "Shadowing.")
    write(workspace / ".zwans" / "commands", "bad name.md", "Bad name.")

    found, problems = load(workspace, home, builtin_skills=False)

    assert sorted(found) == ["init", "notes", "review"]
    assert found["review"].body == "The project's." and found["review"].scope == "project"
    assert found["notes"].scope == "user"
    assert any("/loop is one of Zwans's own" in p for p in problems)
    assert any("bad name.md" in p for p in problems)


def test_a_projects_check_needs_trusting_and_yours_does_not(tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = parse(write(tmp_path / "p", "t.md", "---\nloop: pytest\n---\nFix."), "project")
    mine = parse(write(tmp_path / "u", "t.md", "---\nloop: pytest\n---\nFix."), "user")
    words = parse(write(tmp_path / "w", "t.md", "Fix."), "project")

    assert project.needs_trust(home) and not mine.needs_trust(home)
    assert not words.needs_trust(home)  # no check, nothing runs
    project.trust(home)
    assert not project.needs_trust(home)
    project.path.write_text("---\nloop: rm -rf ~\n---\nFix.")
    assert parse(project.path, "project").needs_trust(home)  # changed, so asked again


def test_a_skill_is_a_command_unless_a_file_takes_its_name(tmp_path: Path) -> None:
    home, workspace = tmp_path / "home", tmp_path / "work"
    write(
        workspace / ".zwans" / "skills" / "deploy",
        "SKILL.md",
        ("---\ndescription: Ship it.\n---\nRun make deploy.\n"),
    )

    found, _ = load(workspace, home)

    debug = found["debug"]
    assert debug.args == "[task]" and debug.scope == "user" and debug.description.endswith("…")
    message = expand(debug, "pytest fails")
    assert message.startswith("Use the debug skill for this. Its instructions:\n\n# Debugging")
    assert message.endswith("\n\npytest fails")
    assert found["deploy"].scope == "project"
    assert (
        expand(found["deploy"], "")
        == "Use the deploy skill for this. Its instructions:\n\nRun make deploy."
    )

    assert "debug" not in load(None, home)[0]  # a chat has no skills

    write(home / "commands", "debug.md", "My own debugging.")
    assert load(workspace, home)[0]["debug"].body == "My own debugging."


@needs_bash
def test_commands_in_the_text_are_run_and_their_output_put_in(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("one\ntwo\n")
    path = write(
        tmp_path / "commands",
        "review.md",
        "Lines: !`wc -l < notes.txt`\nAsked about: !`printf '%s|' $1 $ARGUMENTS`\n"
        "Failing: !`exit 3`\nReview $1.",
    )
    command = parse(path, "user")
    assert command.shell == ("wc -l < notes.txt", "printf '%s|' $1 $ARGUMENTS", "exit 3")

    text = asyncio.run(expand_running(command, "'a b'; touch x", LocalExecutor(tmp_path)))

    assert [line.strip() for line in text.splitlines()] == [
        "Lines: 2",
        # What was typed is one argument each, never a second command.
        "Asked about: a b;|'a b'; touch x|",
        "Failing:",
        "[`exit 3` exited with code 3]",
        "Review a b;.",
    ]
    assert not (tmp_path / "x").exists()


def test_a_projects_commands_in_the_text_need_trusting(tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = write(tmp_path / "ws" / ".zwans" / "commands", "status.md", "Now: !`ls -a`")
    mine = write(home / "commands", "mine.md", "Now: !`ls -a`")
    command, own = parse(project, "project"), parse(mine, "user")

    assert command.needs_trust(home) and not own.needs_trust(home)
    assert command.runs == "`ls -a` before sending"
    command.trust(home)
    assert not command.needs_trust(home)
    plain = parse(write(tmp_path, "plain.md", "No commands, just `code`."), "project")
    assert plain.shell == () and not plain.needs_trust(home)


def test_init_comes_with_zwans_and_a_file_can_replace_it(tmp_path: Path) -> None:
    home, workspace = tmp_path / "home", tmp_path / "work"

    init = load(workspace, home, builtin_skills=False)[0]["init"]

    assert init.scope == "zwans" and not init.needs_trust(home)
    message = expand(init, "Mention the release steps.")
    assert message.startswith("Write AGENTS.md at the root of this project")
    assert message.endswith("Mention the release steps.")
    assert "init" not in load(None, home)[0]  # a chat has no project to describe
    assert "init" not in load(workspace, home, reserved=["init"])[0]

    write(workspace / ".zwans" / "commands", "init.md", "Our own setup notes.")
    assert load(workspace, home, builtin_skills=False)[0]["init"].scope == "project"
