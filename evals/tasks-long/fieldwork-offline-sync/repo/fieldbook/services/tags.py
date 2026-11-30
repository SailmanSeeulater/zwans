"""Tags on sites, assets and findings: lower case words, kept sorted and without repeats."""

from collections import Counter

from fieldbook import ids
from fieldbook.errors import NotFound, ValidationError
from fieldbook.services.base import Service
from fieldbook.text import clean_tags

TAGGABLE = ("sites", "assets", "findings")


def taggable_table(record_id: str) -> str:
    table = ids.table_of(record_id)
    if table not in TAGGABLE:
        raise ValidationError(f"{record_id} can't have tags (only sites, assets and findings).")
    return table


class TagService(Service):
    def _change(self, record_id: str, add=(), remove=()) -> list[str]:
        table = taggable_table(record_id)
        row = self.store.get(table, record_id)
        if row is None:
            raise NotFound(ids.KINDS[table], record_id)
        add = self.checked(clean_tags, add)
        remove = self.checked(clean_tags, remove)
        tags = sorted((set(row.get("tags", [])) | set(add)) - set(remove))
        if tags != row.get("tags", []):
            row["tags"] = tags
            self.store.put(table, row)
            self.emit(f"{ids.KINDS[table]}.changed", row, changed=["tags"])
        return tags

    def tag(self, record_id: str, tags) -> list[str]:
        return self._change(record_id, add=tags)

    def untag(self, record_id: str, tags) -> list[str]:
        return self._change(record_id, remove=tags)

    def tagged(self, tag: str) -> list[str]:
        tag = tag.strip().lower()
        found = []
        for table in TAGGABLE:
            found.extend(row["id"] for row in self.store.rows(table) if tag in row.get("tags", []))
        return found

    def counts(self) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for table in TAGGABLE:
            for row in self.store.rows(table):
                counter.update(row.get("tags", []))
        return dict(sorted(counter.items()))
