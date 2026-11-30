"""The full-text search index over candidates.

A candidate is found by the words of their name, their email addresses, phone digits,
tags, source, the text of their notes and the titles of the jobs they applied for. The
index lives in memory: it is rebuilt when a file is opened and kept current from the bus.
"""

from collections import defaultdict

from hirelane import ids
from hirelane.events import Bus, Event
from hirelane.index.tokens import candidate_words, text_words
from hirelane.store import Store
from hirelane.text import words


class SearchIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._words: dict[str, set[str]] = defaultdict(set)  # word -> candidate ids
        self._by_candidate: dict[str, set[str]] = defaultdict(set)

    def attach(self, bus: Bus) -> None:
        bus.subscribe("*", self._on_event)

    def rebuild(self) -> None:
        self._words.clear()
        self._by_candidate.clear()
        for row in self.store.rows("candidates"):
            self.reindex(row["id"])

    def reindex(self, candidate_id: str) -> None:
        for word in self._by_candidate.pop(candidate_id, set()):
            self._words[word].discard(candidate_id)
        candidate = self.store.get("candidates", candidate_id)
        if candidate is None:
            return
        found = candidate_words(candidate)
        for note in self.store.find("notes", candidate_id=candidate_id):
            found |= text_words(note["text"])
        for application in self.store.find("applications", candidate_id=candidate_id):
            job = self.store.get("jobs", application["job_id"])
            if job:
                found |= text_words(job["title"])
        self._by_candidate[candidate_id] = found
        for word in found:
            self._words[word].add(candidate_id)

    def search(self, text: str) -> list[str]:
        """Ids of the candidates matching every word; the last word may be a prefix."""
        terms = words(text) or [text.strip().casefold()]
        terms = [term for term in terms if term]
        if not terms:
            return []
        result: set[str] | None = None
        for position, term in enumerate(terms):
            if position == len(terms) - 1:
                matches = set()
                for word, owners in self._words.items():
                    if word.startswith(term):
                        matches |= owners
            else:
                matches = set(self._words.get(term, set()))
            result = matches if result is None else result & matches
        return sorted(result or (), key=ids.sort_key)

    def _on_event(self, event: Event) -> None:
        if event.name.startswith("job."):
            for application in self.store.find("applications", job_id=event.record_id):
                self.reindex(application["candidate_id"])
        elif event.candidate_id:
            self.reindex(event.candidate_id)
