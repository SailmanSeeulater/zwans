import asyncio
import re
from pathlib import Path

import pytest

from zwans.executor.local import LocalExecutor
from zwans.ext.skills import (
    BUILTIN,
    Skill,
    find_skills,
    skill_folders,
    split_front_matter,
    suggestion,
)
from zwans.messages import Message, TextBlock, ToolUseBlock
from zwans.policy.engine import Permissions
from zwans.policy.rules import Decision, Policy
from zwans.prompt import system_prompt
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.session import Session
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.skill import SkillInput, SkillTool


def write_skill(root: Path, folder: str, front: str, body: str = "Do the thing.") -> Path:
    path = root / folder / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{front}\n---\n{body}\n", encoding="utf-8")
    return path.parent


def test_front_matter_is_split_from_the_instructions() -> None:
    fields, rest = split_front_matter(
        "---\nname: notes\ndescription: 'Write notes: short ones.'\n---\n# Notes\nBe brief.\n"
    )
    assert fields == {"name": "notes", "description": "Write notes: short ones."}
    assert rest == "# Notes\nBe brief."
    assert split_front_matter("No front matter.") == ({}, "No front matter.")


def test_skills_are_found_and_a_projects_skill_wins_over_the_users(tmp_path: Path) -> None:
    home, workspace = tmp_path / "home", tmp_path / "ws"
    write_skill(home / "skills", "release", "description: The user's release notes.")
    write_skill(home / "skills", "review", "name: code-review\ndescription: Review a diff.")
    write_skill(home / "skills", "nameless", "name: no-description")
    write_skill(workspace / ".zwans" / "skills", "release", "description: The project's.")

    skills = find_skills(skill_folders(workspace, home))

    described = {skill.name: skill.description for skill in skills}
    assert described == {"release": "The project's.", "code-review": "Review a diff."}


def test_yaml_block_values_come_back_as_one_line() -> None:
    fields, _ = split_front_matter(
        "---\nname: pdf\ndescription: >\n  Fill in PDF forms.\n  Use for any .pdf file.\n"
        "license: MIT\n---\nBody\n"
    )
    assert fields == {
        "name": "pdf",
        "description": "Fill in PDF forms. Use for any .pdf file.",
        "license": "MIT",
    }


def test_claude_code_skills_are_found_and_zwans_ones_win(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    write_skill(workspace / ".claude" / "skills", "deploy", "description: Claude Code's deploy.")
    write_skill(workspace / ".claude" / "skills", "lint", "description: Run the linters.")
    write_skill(workspace / ".zwans" / "skills", "deploy", "description: Zwans's deploy.")

    skills = find_skills(skill_folders(workspace, None))

    described = {skill.name: skill.description for skill in skills}
    assert described == {"deploy": "Zwans's deploy.", "lint": "Run the linters."}


def test_only_names_and_descriptions_go_in_the_system_prompt(tmp_path: Path) -> None:
    write_skill(tmp_path, "release", "description: Write release notes.", body="SECRET STEPS")
    skills = find_skills([tmp_path])

    prompt = system_prompt(tmp_path, "bash", [], skills=skills)

    assert "- release: Write release notes." in prompt
    assert "SECRET STEPS" not in prompt
    assert "Skill tool" not in system_prompt(tmp_path, "bash", [])


def run_skill(tool: SkillTool, tmp_path: Path, **args: str) -> str:
    ctx = ToolContext(executor=LocalExecutor(tmp_path))
    return asyncio.run(tool.run(SkillInput.model_validate(args), ctx)).content


def test_the_skill_tool_loads_instructions_and_lists_other_files(tmp_path: Path) -> None:
    folder = write_skill(tmp_path / "skills", "release", "description: Notes.", "Use the template.")
    (folder / "template.md").write_text("## Changes\n", encoding="utf-8")
    tool = SkillTool(find_skills([tmp_path / "skills"]))

    loaded = run_skill(tool, tmp_path, name="release")

    assert loaded.startswith("Use the template.")
    assert "description" not in loaded
    assert "- template.md" in loaded
    assert run_skill(tool, tmp_path, name="release", file="template.md") == "## Changes\n"


def test_the_skill_tool_refuses_unknown_skills_and_files_outside_the_folder(
    tmp_path: Path,
) -> None:
    write_skill(tmp_path / "skills", "release", "description: Notes.")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    tool = SkillTool(find_skills([tmp_path / "skills"]))

    with pytest.raises(ToolError, match="Skills: release"):
        run_skill(tool, tmp_path, name="deploy")
    with pytest.raises(PermissionError):
        run_skill(tool, tmp_path, name="release", file="../../secret.txt")


def test_loading_a_skill_needs_no_approval_but_counts_as_untrusted(tmp_path: Path) -> None:
    executor = LocalExecutor(tmp_path)
    perms = Permissions(Policy.default(), executor.contains, executor.relative)
    tool = SkillTool([])

    assert perms.check(tool, {"name": "x"}).decision == Decision.ALLOW
    assert perms.observe(tool.name, is_error=False)
    assert perms.tainted


def builtin_skill(name: str) -> Skill:
    return next(skill for skill in find_skills([BUILTIN]) if skill.name == name)


def test_the_librarys_index_and_its_guides_agree(tmp_path: Path) -> None:
    library = builtin_skill("library")
    index = library.instructions()

    assert set(re.findall(r"`([\w-]+\.md)`", index)) == set(library.other_files())
    for guide in library.other_files():
        text = library.read(guide)
        named = set(re.findall(r"`([\w-]+\.md)`", text)) - {"SKILL.md"}
        assert named <= set(library.other_files()), f"{guide} points to a guide that isn't there"
        # A guide is read whole into a small model's context, so it has to stay a page or two.
        assert len(text) < 9000, f"{guide} is too long to load at once"
    # The index is loaded first every time, and its description is in every session's prompt.
    assert len(index) < 2500 and len(library.description) < 450


def test_a_guide_loads_in_one_call_from_the_index(tmp_path: Path) -> None:
    tool = SkillTool([builtin_skill("library")])

    assert "website.md" in run_skill(tool, tmp_path, name="library")
    assert run_skill(tool, tmp_path, name="library", file="website.md").startswith("# A website")


GUIDES = {
    "website.md": [
        "Make a website for my coffee shop in this folder, starting at index.html.",
        "I teach piano and need a website. Put it in this folder.",
        "can you build me a landing page for my app",
        "redesign my portfolio",
    ],
    "resume.md": ["Write my resume for the job in job.md", "tailor my CV to this posting"],
    "open-source.md": [
        "Is there an open source library that reads EPUB files in Python?",
        "find me a github repo that does speech to text locally",
    ],
    "": [
        # ui.md isn't named: with it a small model made better looking pages that worked less
        # often (evals/library/README.md).
        "Build a settings screen for a music app as one file, settings.html.",
        "improve the sign up form",
        "The tests in tests/test_forms.py fail. Find out why and fix it.",
        "Rename the function load_rows to read_rows everywhere.",
        "What does the website's deploy script do?",
        "Resume the download where it stopped.",
        "Write a Python script that sums the amount column of sales.csv.",
        "Fix the bug where the form is sent twice",
        "Which function calls parse_library?",
        "Upgrade the requests package and run the tests",
        "continue",
    ],
}


def test_a_message_a_guide_is_for_names_that_guide() -> None:
    library = builtin_skill("library")
    for guide, messages in GUIDES.items():
        for message in messages:
            hint = suggestion(message, [library])
            assert (f'file="{guide}"' in hint) if guide else hint == "", message


def test_a_guide_is_named_once_and_not_after_it_was_loaded(tmp_path: Path) -> None:
    write_skill(tmp_path, "notes", "name: notes\ndescription: Notes.\nwhen: release notes")
    skills = find_skills([tmp_path])

    hint = suggestion("Write the RELEASE NOTES", skills)

    assert 'Skill(name="notes")' in hint
    said = [Message(role="user", content=[TextBlock(text=hint)])]
    assert suggestion("Now fix the release notes", skills, said) == ""
    call = ToolUseBlock(id="1", name="Skill", input={"name": "notes"})
    loaded = [Message(role="assistant", content=[call])]
    assert suggestion("Now fix the release notes", skills, loaded) == ""


def test_a_projects_skill_cant_bring_a_pattern_that_never_finishes(tmp_path: Path) -> None:
    write_skill(tmp_path, "slow", "name: slow\ndescription: Slow.\nwhen: (a+)+$|x*y*z*")

    skills = find_skills([tmp_path])

    assert suggestion("a" * 20_000 + "!", skills) == ""  # words, not a regular expression


def test_the_model_reads_which_guide_to_load_beside_the_message(tmp_path: Path) -> None:
    said = ModelResponse(content=[TextBlock(text="ok")], stop_reason="end_turn")
    ctx = ToolContext(executor=LocalExecutor(tmp_path))
    tool = SkillTool([builtin_skill("library")])
    session = Session(FakeProvider([said, said]), [tool], ctx, "", listeners=[])

    asyncio.run(session.send("Make a website for my shop."))
    # The call without its file still gets the guide, not the index.
    assert run_skill(tool, tmp_path, name="library").startswith("# A website")
    asyncio.run(session.send("Thanks! Make the website green."))

    sent = [[b.text for b in m.content if isinstance(b, TextBlock)] for m in session.messages]
    assert sent[0][0] == "Make a website for my shop." and 'file="website.md"' in sent[0][1]
    assert "| The task |" in run_skill(tool, tmp_path, name="library")  # nothing was named now
    assert sent[2] == ["Thanks! Make the website green."]
    assert session.prompt_of(1) == "Make a website for my shop."  # what going back restores


def test_zwans_comes_with_a_debug_skill_that_the_users_or_projects_replaces(
    tmp_path: Path,
) -> None:
    home, workspace = tmp_path / "home", tmp_path / "ws"

    debug = builtin_skill("debug")
    assert "reproduce it" in debug.description
    steps = debug.instructions()
    assert "## 4. Trace backwards" in steps and "Bisect" in steps

    write_skill(workspace / ".zwans" / "skills", "debug", "description: The project's way.")
    found = {s.name: s for s in find_skills(skill_folders(workspace, home, builtin=True))}
    assert found["debug"].description == "The project's way."
    assert find_skills(skill_folders(tmp_path / "empty", None)) == []  # builtin_skills = false
