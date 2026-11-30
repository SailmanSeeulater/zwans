"""Titles and their copies.

A title is a book (or a film, or a score); a copy is one physical item with a barcode, a
home branch and the branch it's at now. Barcodes are unique; when none is given, the next
free one is made from the home branch's code ("MAIN-0001"). An ISBN, if given, must be a
valid ISBN-10 or ISBN-13 and unique among titles.
"""

from shelfwise import ids
from shelfwise.errors import InvalidValue, NotFound, StateError
from shelfwise.models import Copy, Title
from shelfwise.services.base import Service
from shelfwise.text import clean_isbn, isbn_ok


class CatalogueService(Service):
    def __init__(self, ctx, branches) -> None:
        super().__init__(ctx)
        self.branches = branches

    # -- titles -----------------------------------------------------------------------

    def add_title(
        self,
        title: str,
        author: str = "",
        isbn: str = "",
        year: int | None = None,
        subjects: list[str] | None = None,
    ) -> Title:
        if not title.strip():
            raise InvalidValue("error.empty_title")
        isbn = self._check_isbn(isbn)
        record = Title(
            id=ids.next_id(self.store, "titles"),
            title=title.strip(),
            author=author.strip(),
            isbn=isbn,
            year=self._check_year(year),
            subjects=self._subjects(subjects),
            added_on=self.today(),
        )
        self.store.put("titles", record.to_row())
        self.bus.publish("title.created", record.id)
        return record

    def edit_title(self, title_id: str, **changes) -> Title:
        record = self.title(title_id)
        row = record.to_row()
        for key, value in changes.items():
            if value is None:
                continue
            if key == "title":
                if not value.strip():
                    raise InvalidValue("error.empty_title")
                row["title"] = value.strip()
            elif key == "author":
                row["author"] = value.strip()
            elif key == "isbn":
                row["isbn"] = self._check_isbn(value, exclude=title_id)
            elif key == "year":
                row["year"] = self._check_year(value)
            elif key == "subjects":
                row["subjects"] = self._subjects(value)
            else:
                raise InvalidValue("error.no_title_field", field=key)
        self.store.put("titles", row)
        self.bus.publish("title.updated", title_id)
        return Title.from_row(row)

    def title(self, title_id: str) -> Title:
        row = self.store.get("titles", title_id)
        if row is None:
            raise NotFound("error.no_title", id=title_id)
        return Title.from_row(row)

    def titles(self) -> list[Title]:
        return [Title.from_row(row) for row in self.store.rows("titles")]

    def find_isbn(self, isbn: str) -> Title | None:
        isbn = clean_isbn(isbn)
        for row in self.store.rows("titles"):
            if row.get("isbn") == isbn:
                return Title.from_row(row)
        return None

    def _check_isbn(self, isbn: str, exclude: str | None = None) -> str:
        if not isbn:
            return ""
        cleaned = clean_isbn(isbn)
        if not isbn_ok(cleaned):
            raise InvalidValue("error.bad_isbn", isbn=isbn)
        other = self.find_isbn(cleaned)
        if other is not None and other.id != exclude:
            raise InvalidValue("error.isbn_taken", isbn=cleaned, id=other.id)
        return cleaned

    @staticmethod
    def _check_year(year) -> int | None:
        if year in (None, ""):
            return None
        try:
            number = int(year)
        except (TypeError, ValueError):
            raise InvalidValue("error.bad_year", year=year) from None
        if not 1400 <= number <= 2100:
            raise InvalidValue("error.bad_year", year=year)
        return number

    @staticmethod
    def _subjects(subjects: list[str] | None) -> list[str]:
        seen: list[str] = []
        for subject in subjects or []:
            subject = subject.strip().lower()
            if subject and subject not in seen:
                seen.append(subject)
        return sorted(seen)

    # -- copies -----------------------------------------------------------------------

    def add_copy(self, title_id: str, branch_ref: str, barcode: str | None = None) -> Copy:
        title = self.title(title_id)
        branch = self.branches.get(branch_ref)
        if barcode:
            barcode = barcode.strip().upper()
            if self.find_barcode(barcode) is not None:
                raise InvalidValue("error.barcode_taken", barcode=barcode)
        else:
            barcode = self._next_barcode(branch.code)
        copy = Copy(
            id=ids.next_id(self.store, "copies"),
            title_id=title.id,
            barcode=barcode,
            home_branch=branch.id,
            branch=branch.id,
            added_on=self.today(),
        )
        self.store.put("copies", copy.to_row())
        self.bus.publish("copy.created", copy.id, title_id=title.id)
        return copy

    def _next_barcode(self, code: str) -> str:
        used = {row["barcode"] for row in self.store.rows("copies")}
        number = 1
        while f"{code}-{number:04d}" in used:
            number += 1
        return f"{code}-{number:04d}"

    def find_barcode(self, barcode: str) -> Copy | None:
        barcode = barcode.strip().upper()
        for row in self.store.rows("copies"):
            if row["barcode"] == barcode:
                return Copy.from_row(row)
        return None

    def copy(self, ref: str) -> Copy:
        row = self.store.get("copies", ref)
        if row is not None:
            return Copy.from_row(row)
        found = self.find_barcode(ref)
        if found is None:
            raise NotFound("error.no_copy", barcode=ref.strip().upper())
        return found

    def copies_of(self, title_id: str) -> list[Copy]:
        return [Copy.from_row(row) for row in self.store.find("copies", title_id=title_id)]

    def save_copy(self, copy: Copy) -> None:
        self.store.put("copies", copy.to_row())
        self.bus.publish("copy.updated", copy.id, title_id=copy.title_id)

    def mark_lost(self, ref: str) -> Copy:
        copy = self.copy(ref)
        if copy.status == "lost":
            raise StateError("error.copy_already_lost", barcode=copy.barcode)
        if copy.status == "withdrawn":
            raise StateError("error.copy_already_withdrawn", barcode=copy.barcode)
        updated = copy.moved(status="lost")
        self.save_copy(updated)
        return updated

    def withdraw(self, ref: str) -> Copy:
        copy = self.copy(ref)
        if copy.status == "on_loan":
            raise StateError("error.copy_on_loan_withdraw", barcode=copy.barcode)
        if copy.status == "withdrawn":
            raise StateError("error.copy_already_withdrawn", barcode=copy.barcode)
        updated = copy.moved(status="withdrawn")
        self.save_copy(updated)
        return updated

    def lendable(self, title_id: str) -> list[Copy]:
        return [c for c in self.copies_of(title_id) if c.status not in ("lost", "withdrawn")]
