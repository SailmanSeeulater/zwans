"""Saved filters: a query with a name, kept in the data file, run on demand."""

from taskforge import ids
from taskforge.errors import Conflict, InvalidValue, NotFound
from taskforge.models import SavedFilter
from taskforge.query import parse
from taskforge.services.base import Service
from taskforge.compat import reword_query


class FilterService(Service):
    def save(self, name: str, query: str, owner: str = "") -> SavedFilter:
        name = name.strip()
        if not name:
            raise InvalidValue("A filter needs a name.")
        query = reword_query(query.strip())
        if not query:
            raise InvalidValue("A filter needs a query.")
        parse(query)  # refuse a query that wouldn't run
        if self._by_name(name) is not None:
            raise Conflict(f"There is already a filter called {name!r}.")
        saved = SavedFilter(
            id=ids.next_id(self.store, "filters"),
            name=name,
            query=query,
            owner=owner.strip(),
            created_at=self.clock(),
        )
        self.store.put("filters", saved.to_row())
        return saved

    def _by_name(self, name: str) -> SavedFilter | None:
        for row in self.store.rows("filters"):
            if row["name"].casefold() == name.casefold():
                return SavedFilter.from_row(row)
        return None

    def get(self, name_or_id: str) -> SavedFilter:
        row = self.store.get("filters", name_or_id)
        if row is not None:
            return SavedFilter.from_row(row)
        found = self._by_name(name_or_id)
        if found is None:
            raise NotFound("filter", name_or_id)
        return found

    def all(self, owner: str | None = None) -> list[SavedFilter]:
        saved = [SavedFilter.from_row(row) for row in self.store.rows("filters")]
        return [f for f in saved if owner is None or f.owner == owner]

    def delete(self, name_or_id: str) -> None:
        saved = self.get(name_or_id)
        self.store.delete("filters", saved.id)
