"""Skills: folders of instructions for particular kinds of task, loaded only when needed.

A skill is a folder with a SKILL.md, in ~/.zwans/skills/, or in a project's .zwans/skills/
or .claude/skills/ (where Claude Code keeps them, so those work too). A few come with Zwans,
in src/zwans/skills/:

    ---
    name: release-notes
    description: Write release notes from the git log. Use when asked for a changelog.
    ---
    (the instructions)

Only the names and descriptions go in the system prompt. The model reads the rest with the
Skill tool when a task calls for it, so a dozen skills cost a few lines of context until one
is used. A skill's folder can hold other files (templates, scripts, references) that the
model loads the same way.

A small model reads those descriptions and starts on the task anyway: in 8 tasks a skill
covered, qwen3.5:4b loaded it in none, and in all 8 once the user's message named it. So a
SKILL.md, or another .md file in its folder, can say which messages it's for, and Zwans
points the model to it (`suggestion`). `when` is words the message has, in this order and in
one sentence, with | between those that will do as well and ... between one and the next:

    when: write|draft|update ... release notes|changelog
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from zwans.messages import Message, TextBlock, ToolUseBlock

FILE_NAME = "SKILL.md"
# The skills that come with Zwans, such as debug.
BUILTIN = Path(__file__).resolve().parent.parent / "skills"
HINT_MARK = "<skill_hint>"


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    folder: Path
    when: tuple[tuple[str, re.Pattern[str]], ...] = ()  # its files, and the messages they're for

    def instructions(self) -> str:
        return split_front_matter(self.read(FILE_NAME))[1].strip()

    def read(self, file: str) -> str:
        """A file from the skill's folder. Raises OSError for anything outside it."""
        path = (self.folder / file).resolve()
        if not path.is_relative_to(self.folder):
            raise PermissionError(f"{file} is outside the skill's folder")
        return path.read_text(encoding="utf-8-sig")

    def guide(self, file: str) -> str:
        """Another file for the model to read: a .md file without its front matter."""
        text = self.read(file)
        return split_front_matter(text)[1].lstrip("\n") if file.endswith(".md") else text

    def other_files(self) -> list[str]:
        files = (p for p in self.folder.rglob("*") if p.is_file() and p.name != FILE_NAME)
        return sorted(p.relative_to(self.folder).as_posix() for p in files)


def find_skills(folders: list[Path]) -> list[Skill]:
    """The skills in these folders, in order. A later folder's skill replaces an earlier one
    with the same name, so a project's skill wins over the user's."""
    found: dict[str, Skill] = {}
    for folder in folders:
        if not folder.is_dir():
            continue
        for skill_file in sorted(folder.glob(f"*/{FILE_NAME}")):
            skill = _load(skill_file)
            if skill is not None:
                found[skill.name] = skill
    return list(found.values())


def suggested(text: str, skills: Iterable[Skill]) -> tuple[str, str] | None:
    """The skill and the file of it that `text`, a user's message, asks for. When several
    match, it's the one whose words come first."""
    found = [
        (match.end(), skill.name, file)
        for skill in skills
        for file, pattern in skill.when
        if (match := pattern.search(text))
    ]
    return min(found)[1:] if found else None


def suggestion(text: str, skills: Iterable[Skill], messages: Sequence[Message] = ()) -> str:
    """A note naming the skill's file that `text` asks for, or "" with none, or when the
    conversation in `messages` already names or has loaded it."""
    match = suggested(text, skills)
    if match is None:
        return ""
    name, file = match
    call = f'name="{name}"' + ("" if file == FILE_NAME else f', file="{file}"')
    note = (
        f"{HINT_MARK}Zwans has a guide for this kind of task. Load it before anything else: "
        f"Skill({call}). If the task turns out to be something else, carry on "
        "without it.</skill_hint>"
    )
    return "" if _said_or_loaded(note, call, messages) else note


def is_hint(text: str) -> bool:
    return text.startswith(HINT_MARK)


def _said_or_loaded(note: str, call: str, messages: Sequence[Message]) -> bool:
    for message in messages:
        for block in message.content:
            if isinstance(block, TextBlock) and block.text == note:
                return True
            if isinstance(block, ToolUseBlock) and block.name == "Skill":
                name, file = block.input.get("name"), block.input.get("file")
                if call == f'name="{name}"' + (f', file="{file}"' if file else ""):
                    return True
    return False


def skill_folders(workspace: Path, home: Path | None, builtin: bool = False) -> list[Path]:
    """Where to look, in order: a later folder's skill replaces an earlier one's, so the
    user's and the project's replace the ones that come with Zwans."""
    folders = [BUILTIN] if builtin else []
    if home is not None:
        folders.append(home / "skills")
    return [*folders, workspace / ".claude" / "skills", workspace / ".zwans" / "skills"]


BLOCK_MARKERS = (">", ">-", ">+", "|", "|-", "|+")  # YAML's folded and literal blocks


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Read simple `key: value` front matter between --- lines. Returns it and the rest.
    A value can also be a YAML block (`description: >` with indented lines below it),
    which comes back as one line."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            break
    else:
        return {}, text
    fields: dict[str, str] = {}
    block: str | None = None  # the key whose indented lines are being gathered
    for line in lines[1:end]:
        if block is not None and (not line.strip() or line[:1] in " \t"):
            fields[block] = f"{fields[block]} {line.strip()}".strip()
            continue
        block = None
        key, sep, value = line.partition(":")
        if sep and key.strip():
            value = value.strip()
            if value in BLOCK_MARKERS:
                block, value = key.strip(), ""
            elif len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            fields[key.strip()] = value
    return fields, "\n".join(lines[end + 1 :])


def _load(skill_file: Path) -> Skill | None:
    try:
        text = skill_file.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    fields, _ = split_front_matter(text)
    name = fields.get("name") or skill_file.parent.name
    description = fields.get("description", "").strip()
    if not description:
        return None  # the model would have no way to know when to use it
    folder = skill_file.parent.resolve()
    return Skill(name=name, description=description, folder=folder, when=_when(folder))


def _when(folder: Path) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """The .md files at the top of a skill's folder that say which messages they're for."""
    found = []
    for path in sorted(folder.glob("*.md")):
        try:
            fields, _ = split_front_matter(path.read_text(encoding="utf-8-sig"))
            if fields.get("when"):
                found.append((path.name, word_pattern(fields["when"])))
        except (OSError, UnicodeDecodeError):
            continue  # the skill still loads by name
    return tuple(found)


def word_pattern(when: str) -> re.Pattern[str]:
    """The words of `when` as a regular expression. A skill can come with a project someone
    else wrote, so it doesn't get to give one itself: some never finish."""
    groups = []
    for group in when.split("..."):
        words = (re.escape(word.strip()).replace(r"\*", r"[\w-]*") for word in group.split("|"))
        groups.append(rf"\b(?:{'|'.join(word for word in words if word)})s?\b")
    # A sentence ends at a . that has a space after it: the one in report.md doesn't end one.
    between = r"(?:[^.!?\n]|[.!?](?=\S)){0,60}?"
    return re.compile(between.join(groups), re.IGNORECASE)
