"""The catalogue search index, in memory.

Titles are found by the words of their title, author and subjects, and by ISBN. Every
word of the query must match; the last one may be the start of a word. The index is
built when the library opens and kept current from the event bus.
"""

from collections import defaultdict

from shelfwise import ids
from shelfwise.events import Bus, Event
from shelfwise.storage import Store
from shelfwise.text import words


class SearchIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._words: dict[str, set[str]] = defaultdict(set)
        self._by_title: dict[str, set[str]] = {}

    def attach(self, bus: Bus) -> None:
        bus.subscribe("title.created", self._on_title)
        bus.subscribe("title.updated", self._on_title)

    def rebuild(self) -> None:
        self._words = defaultdict(set)
        self._by_title = {}
        for row in self.store.rows("titles"):
            self._add(row)

    def _terms(self, row: dict) -> set[str]:
        terms = set(words(row["title"])) | set(words(row.get("author", "")))
        for subject in row.get("subjects", []):
            terms |= set(words(subject))
        if row.get("isbn"):
            terms.add(row["isbn"].lower())
        return terms

    def _add(self, row: dict) -> None:
        terms = self._terms(row)
        self._by_title[row["id"]] = terms
        for term in terms:
            self._words[term].add(row["id"])

    def _remove(self, title_id: str) -> None:
        for term in self._by_title.pop(title_id, set()):
            self._words[term].discard(title_id)

    def _on_title(self, event: Event) -> None:
        self._remove(event.record_id)
        row = self.store.get("titles", event.record_id)
        if row is not None:
            self._add(row)

    def search(self, text: str) -> list[str]:
        compact = text.replace("-", "").replace(" ", "")
        query = [compact.lower()] if compact[:-1].isdigit() and len(compact) in (10, 13) else words(text)
        if not query:
            return []
        found: set[str] | None = None
        for position, term in enumerate(query):
            if position == len(query) - 1:
                matches = set().union(
                    *(hits for word, hits in self._words.items() if word.startswith(term))
                )
            else:
                matches = set(self._words.get(term, set()))
            found = matches if found is None else found & matches
        return sorted(found or set(), key=ids.sort_key)
