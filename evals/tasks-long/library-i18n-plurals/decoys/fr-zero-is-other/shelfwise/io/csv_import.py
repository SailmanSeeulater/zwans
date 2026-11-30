"""CSV imports: the catalogue and the member list.

Titles: columns `title` (required), `author`, `isbn`, `year`, `subjects` (separated by
`;`), `branch` and `copies` (how many copies to add at that branch, default 0). A row
whose ISBN is already in the catalogue updates that title (the author, year and subjects
it gives) and adds its copies; any other row adds a title.

Members: columns `name` and `card` (required), `email`, `branch` and `language` (a
language code, or empty for none). A row whose card is already known updates that
member's name, email, branch and language (an empty cell leaves it as it is); any other
row adds a member, who gets a welcome notice like any new member, in their language.

A row that can't be used is skipped and reported with its line number (the header is
line 1) and the error that stopped it, which the CLI shows in its own language; the rest
still go in. The whole import is one undo step.
"""

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from shelfwise.errors import InvalidValue, LibraryError
from shelfwise.i18n import check_language
from shelfwise.text import card_ok, clean_card, clean_isbn, isbn_ok


@dataclass
class ImportResult:
    added: int = 0
    updated: int = 0
    skipped: list[tuple[int, LibraryError]] = field(default_factory=list)


def _read(source: str | Path, required: tuple[str, ...]) -> list[tuple[int, dict]]:
    if isinstance(source, Path):
        try:
            text = source.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise InvalidValue("error.cant_read", path=source, reason=exc.strerror) from None
    else:
        text = source
    reader = csv.DictReader(io.StringIO(text))
    columns = [name.strip().lower() for name in reader.fieldnames or []]
    for name in required:
        if name not in columns:
            raise InvalidValue("error.missing_column", column=name)
    rows = []
    for line, raw in enumerate(reader, start=2):
        row = {
            (key or "").strip().lower(): (value or "").strip()
            for key, value in raw.items()
            if key is not None
        }
        if any(row.values()):
            rows.append((line, row))
    return rows


def _whole(text: str, what: str) -> int:
    try:
        number = int(text)
    except ValueError:
        raise InvalidValue("error.bad_copies", text=text) from None
    if number < 0:
        raise InvalidValue("error.bad_copies", text=text)
    return number


def import_titles(library, source: str | Path) -> ImportResult:
    rows = _read(source, ("title",))
    result = ImportResult()
    with library.operation("import_titles"):
        for line, row in rows:
            try:
                _title_row(library, row, result)
            except LibraryError as exc:
                result.skipped.append((line, exc))
    return result


def _title_row(library, row: dict, result: ImportResult) -> None:
    if not row.get("title"):
        raise InvalidValue("error.row_no_title")
    isbn = clean_isbn(row.get("isbn", ""))
    if isbn and not isbn_ok(isbn):
        raise InvalidValue("error.bad_isbn", isbn=row["isbn"])
    copies = _whole(row["copies"], "copies") if row.get("copies") else 0
    branch = None
    if copies:
        if not row.get("branch"):
            raise InvalidValue("error.copies_need_branch")
        branch = library.branches.get(row["branch"])
    subjects = [part for part in row.get("subjects", "").split(";") if part.strip()]
    existing = library.catalogue.find_isbn(isbn) if isbn else None
    if existing is None:
        title = library.catalogue.add_title(
            row["title"],
            author=row.get("author", ""),
            isbn=isbn,
            year=row.get("year") or None,
            subjects=subjects,
        )
        result.added += 1
    else:
        title = library.catalogue.edit_title(
            existing.id,
            author=row.get("author") or None,
            year=row.get("year") or None,
            subjects=subjects or None,
        )
        result.updated += 1
    for _ in range(copies):
        library.catalogue.add_copy(title.id, branch.id)


def import_members(library, source: str | Path) -> ImportResult:
    rows = _read(source, ("name", "card"))
    result = ImportResult()
    with library.operation("import_members"):
        for line, row in rows:
            try:
                _member_row(library, row, result)
            except LibraryError as exc:
                result.skipped.append((line, exc))
    return result


def _member_row(library, row: dict, result: ImportResult) -> None:
    card = clean_card(row.get("card", ""))
    if not card_ok(card):
        raise InvalidValue("error.bad_card", card=row.get("card", ""))
    if row.get("branch"):
        library.branches.get(row["branch"])
    language = row.get("language") or None
    if language:
        check_language(language)
    existing = library.members.find_card(card)
    if existing is None:
        library.members.register(
            row.get("name", ""),
            card,
            row.get("email", ""),
            row.get("branch") or None,
            language,
        )
        result.added += 1
    else:
        library.members.update(
            existing.id,
            name=row.get("name") or None,
            email=row.get("email") or None,
            branch=row.get("branch") or None,
            language=language,
        )
        result.updated += 1
