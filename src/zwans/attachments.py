"""Files attached to a message in the web UI: what each one is, and how it reaches the model.

A file is uploaded first and saved in the workspace under .zwans/attachments/, a folder git
is told to ignore. When the message is sent, each file goes to the model in the way that
suits it:

- text and code (CSV and JSON included) up to 100 KB go inside the message, so the model
  needn't spend a step reading them;
- anything else (a PDF, a spreadsheet, a video, a recording, an archive, a Word file, or a
  bigger text file) is named in the message by its path, with the tool that opens it.

Images don't come this way: the web UI sends them with the message as image blocks
(images.py). A chat has no tools, so there a PDF's text goes inside the message instead, and
a file only a tool could open is refused when it's uploaded.

Each file is one text block after what the user wrote, starting with an <attachment> tag
that names it. `listed` reads those tags back, so a turn shows its files wherever its
messages go: live, in a transcript, or in a resumed session.
"""

import html
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from zwans.images import media_type
from zwans.messages import ContentBlock, ImageBlock, Message, TextBlock
from zwans.tools.archives import is_archive
from zwans.tools.base import ToolError
from zwans.tools.documents import is_pdf, read_pdf

FOLDER = ".zwans/attachments"
MAX_FILE_BYTES = 100_000_000  # an upload; a long video is bigger, and can be copied in by hand
MAX_INLINE_BYTES = 100_000  # of text sent inside the message, about 25,000 tokens
MAX_FILES = 10  # per message, besides its images
TAG = "<attachment "

Kind = Literal["image", "pdf", "text", "data", "video", "audio", "archive", "document", "other"]
How = Literal["inline", "saved"]

DATA = {".csv", ".tsv", ".jsonl", ".ndjson", ".parquet", ".xlsx"}
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mpg", ".mpeg", ".wmv"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".aiff", ".wma"}
DOCUMENT = {
    ".doc",
    ".docx",
    ".ppt",
    ".pptx",
    ".xls",
    ".odt",
    ".ods",
    ".odp",
    ".rtf",
    ".pages",
    ".key",
    ".numbers",
    ".epub",
}

# What opens each kind, said to the model after the file's path.
OPENS: dict[str, str] = {
    "pdf": "Open it with Read, which gives a PDF's text page by page (and pictures of "
    "scanned pages).",
    "text": "It's too long to send whole: Read it in parts, or Grep it.",
    "data": "Summarize it with the Data tool (rows, columns and their values), then Read or "
    "query it as needed.",
    "video": "Look at it with the Video tool, which gives frames and a transcript.",
    "audio": "It's a sound recording: get what's said with whisper through Bash when it's "
    "installed, and its length and format with ffprobe.",
    "archive": "Read lists what's in it, and the Archive tool unpacks it.",
    "document": "It's an office document: get its text with a command (textutil on a Mac, "
    "pandoc or LibreOffice elsewhere), or unpack it with the Archive tool, as it's a zip of "
    "XML when its name ends in x.",
    "image": "Look at it with Read.",
    "other": "Find out what it is with Bash (file, xxd) before reading it.",
}


class AttachmentError(ValueError):
    pass


@dataclass(frozen=True)
class Saved:
    """A file that was uploaded: where it is in the workspace and what it is."""

    path: str  # relative to the workspace root, under FOLDER
    name: str  # as the user's file was called
    kind: Kind
    size: int
    how: How  # whether it goes inside the message or is named by its path


def kind_of(data: bytes, name: str) -> Kind:
    """What a file is, from its bytes where they tell and from its name where they don't."""
    suffix = PurePosixPath(name.lower()).suffix
    if media_type(data) is not None:
        return "image"
    if is_pdf(data):
        return "pdf"
    if suffix in DATA:
        return "data"
    if suffix in VIDEO:
        return "video"
    if suffix in AUDIO:
        return "audio"
    if suffix in DOCUMENT:
        return "document"
    if is_archive(data, name):
        return "archive"
    if _is_text(data):
        return "text"
    return "other"


def how_sent(kind: Kind, data: bytes, chat: bool = False) -> How:
    """Inside the message, or named by its path. Raises AttachmentError for a file a chat
    couldn't open."""
    if kind in ("text", "data") and len(data) <= MAX_INLINE_BYTES and _is_text(data):
        return "inline"
    if chat:
        if kind == "pdf":
            return "inline"  # its text, read here
        what = "a file this long" if kind == "text" else f"{_a(kind)} file"
        raise AttachmentError(
            f"A chat has no tools to open {what}. Start a session in a folder to work with it."
        )
    return "saved"


def save(root: Path, name: str, data: bytes, chat: bool = False) -> Saved:
    """Save an uploaded file in the workspace and say how it will be sent. Raises
    AttachmentError for one that's empty, too big, or that a chat couldn't open."""
    shown = clean_name(name)
    if not data:
        raise AttachmentError(f"{shown} is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise AttachmentError(
            f"{shown} is {shown_size(len(data))}; files can be at most "
            f"{shown_size(MAX_FILE_BYTES)}. Copy a bigger one into the project folder and "
            "name it in your message instead."
        )
    kind = kind_of(data, shown)
    how = how_sent(kind, data, chat)
    folder = root / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("# Files attached to messages in Zwans's web UI.\n*\n", encoding="utf-8")
    target = _free(folder, shown)
    target.write_bytes(data)
    return Saved(path=f"{FOLDER}/{target.name}", name=shown, kind=kind, size=len(data), how=how)


def blocks(root: Path, paths: list[str], chat: bool = False) -> list[ContentBlock]:
    """The blocks that send the uploaded files at `paths` with a message. Raises
    AttachmentError for a path that isn't an upload, or one too many."""
    if len(paths) > MAX_FILES:
        raise AttachmentError(f"A message can carry at most {MAX_FILES} files.")
    folder = (root / FOLDER).resolve()
    sent: list[ContentBlock] = []
    for path in paths:
        file = (root / path).resolve()
        if file.parent != folder or not file.is_file() or file.name == ".gitignore":
            raise AttachmentError(f"{path} isn't an attached file. Attach it again.")
        data = file.read_bytes()
        kind = kind_of(data, file.name)
        how = how_sent(kind, data, chat)
        sent += _blocks_for(data, file.name, kind, f"{FOLDER}/{file.name}", how)
    return sent


def reference(name: str, kind: Kind, size: int, path: str) -> TextBlock:
    """The block that names a file in the workspace by its path, with what opens it."""
    body = f"Saved in the workspace at {path}. {OPENS[kind]}"
    return TextBlock(text=f"{_head(name, kind, size, path)}\n{body}\n</attachment>")


def _blocks_for(data: bytes, name: str, kind: Kind, path: str, how: How) -> list[ContentBlock]:
    if how == "saved":
        return [reference(name, kind, len(data), path)]
    head = _head(name, kind, len(data), path)
    if kind == "pdf":
        try:
            output = read_pdf(data, name, "")
        except ToolError as exc:
            return [TextBlock(text=f"{head}\n{exc}\n</attachment>")]
        images: list[ContentBlock] = list(output.images)
        return [TextBlock(text=f"{head}\n{output.content}\n</attachment>"), *images]
    text = data.decode("utf-8-sig", errors="replace")
    return [TextBlock(text=f"{head}\n{text}\n</attachment>")]


def _head(name: str, kind: str, size: int, path: str) -> str:
    return (
        f'{TAG}name="{html.escape(name)}" kind="{kind}" size="{size}" path="{html.escape(path)}">'
    )


def is_note(text: str) -> bool:
    """Whether a text block of a user's message is an attached file, not what they wrote."""
    return text.startswith(TAG)


HEAD = re.compile(r'^<attachment name="([^"]*)" kind="(\w+)" size="(\d+)" path="([^"]*)">')


def listed(message: Message | None) -> list[dict[str, str | int]]:
    """The files attached to a user's message: name, kind, size and path of each."""
    if message is None:
        return []
    found: list[dict[str, str | int]] = []
    for block in message.content:
        if isinstance(block, TextBlock) and (match := HEAD.match(block.text)):
            name, kind, size, path = match.groups()
            found.append(
                {
                    "name": html.unescape(name),
                    "kind": kind,
                    "size": int(size),
                    "path": html.unescape(path),
                }
            )
    return found


def count_images(message: Message | None) -> int:
    """The images the user sent, not those that came with an attached PDF's pages."""
    if message is None:
        return 0
    count = 0
    for block in message.content:
        if isinstance(block, TextBlock) and is_note(block.text):
            break  # the attached files come after the user's own images
        if isinstance(block, ImageBlock):
            count += 1
    return count


def clean_name(name: str) -> str:
    """The file's own name, without folders or characters that would trouble a command."""
    base = PurePosixPath(name.replace("\\", "/")).name.strip()
    base = re.sub(r"[^\w.\- ()+,@]", "_", base).strip(". ")
    return base[:120] or "file"


def _free(folder: Path, name: str) -> Path:
    """A path in `folder` for `name` that isn't taken: report.pdf, then report-2.pdf."""
    target = folder / name
    stem, suffix = target.stem, target.suffix
    number = 2
    while target.exists():
        target = folder / f"{stem}-{number}{suffix}"
        number += 1
    return target


def _is_text(data: bytes) -> bool:
    sample = data[:8192]
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError as exc:
        # A multi-byte character cut off at the end of the sample is still text.
        return exc.start >= len(sample) - 3
    return True


def _a(kind: str) -> str:
    return {
        "pdf": "a PDF",
        "data": "a spreadsheet or data",
        "video": "a video",
        "audio": "an audio",
        "archive": "an archive",
        "document": "an office document",
        "image": "an image",
    }.get(kind, "this kind of")


def shown_size(size: int) -> str:
    if size >= 1_000_000:
        return f"{size / 1_000_000:.1f} MB"
    return f"{max(size // 1000, 1)} KB"
