"""The search index, in memory, rebuilt when the data file is opened and kept current from
the event bus.

Text: each issue is found by the words of its id, title, description, labels and
comments, and by its workspace's name. Facets: for the fields a query most often names,
the index also keeps value -> issue ids, so `find` doesn't have to read every issue.
"""

from bisect import bisect_left
from collections import defaultdict

from taskforge.events import Bus, Event
from taskforge.store import Store
from taskforge.text import words

FACETS = ("workspace", "status", "assignee", "label", "priority", "type")


def facet_values(row: dict) -> dict[str, list[str]]:
    return {
        "workspace": [row["workspace"]],
        "status": [row["status"]],
        "assignee": [row.get("assignee", "")],
        "label": list(row.get("labels", [])),
        "priority": [row.get("priority", "medium")],
        "type": [row.get("type", "task")],
    }


class SearchIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._words: dict[str, set[str]] = defaultdict(set)
        self._by_issue: dict[str, set[str]] = {}
        self._facets: dict[str, dict[str, set[str]]] = {name: defaultdict(set) for name in FACETS}
        self._facets_by_issue: dict[str, dict[str, list[str]]] = {}
        self._vocabulary: list[str] | None = None

    def attach(self, bus: Bus) -> None:
        for name in ("issue.created", "issue.updated", "issue.assigned", "issue.transitioned"):
            bus.subscribe(name, self.on_issue)
        bus.subscribe("comment.added", self.on_issue)
        bus.subscribe("workspace.updated", self.on_workspace)

    # -- building ---------------------------------------------------------------------

    def rebuild(self) -> None:
        self._words.clear()
        self._by_issue.clear()
        self._facets = {name: defaultdict(set) for name in FACETS}
        self._facets_by_issue.clear()
        self._vocabulary = None
        for row in self.store.rows("issues"):
            self.index(row)

    def index(self, row: dict) -> None:
        issue_id = row["id"]
        self.forget(issue_id)
        text = [issue_id, row["title"], row.get("description", ""), " ".join(row["labels"])]
        workspace = self.store.get("workspaces", row["workspace"])
        if workspace is not None:
            text.append(workspace["name"])
        for comment in self.store.find("comments", issue_id=issue_id):
            text.append(comment["body"])
        found = set(words(" ".join(text)))
        self._by_issue[issue_id] = found
        for word in found:
            self._words[word].add(issue_id)
        values = facet_values(row)
        self._facets_by_issue[issue_id] = values
        for name, items in values.items():
            for value in items:
                self._facets[name][value].add(issue_id)
        self._vocabulary = None

    def forget(self, issue_id: str) -> None:
        for word in self._by_issue.pop(issue_id, set()):
            self._words[word].discard(issue_id)
            if not self._words[word]:
                del self._words[word]
        for name, items in self._facets_by_issue.pop(issue_id, {}).items():
            for value in items:
                self._facets[name][value].discard(issue_id)
        self._vocabulary = None

    def on_issue(self, event: Event) -> None:
        if event.issue_id is None:
            return
        row = self.store.get("issues", event.issue_id)
        if row is None:
            self.forget(event.issue_id)
        else:
            self.index(row)

    def on_workspace(self, event: Event) -> None:
        for row in self.store.find("issues", workspace=event.project):
            self.index(row)

    # -- asking -------------------------------------------------------------------------

    def facet(self, name: str, value: str) -> set[str]:
        return set(self._facets[name].get(value, ()))

    def match_words(self, query_words: list[str], prefix_last: bool = True) -> set[str]:
        terms = words(" ".join(query_words))
        if not terms:
            return set(self._by_issue)
        found: set[str] | None = None
        for position, term in enumerate(terms):
            last = position == len(terms) - 1
            hits = self._prefix(term) if (last and prefix_last) else set(self._words.get(term, ()))
            found = hits if found is None else found & hits
        return found or set()

    def _prefix(self, start: str) -> set[str]:
        if self._vocabulary is None:
            self._vocabulary = sorted(self._words)
        hits: set[str] = set()
        position = bisect_left(self._vocabulary, start)
        while position < len(self._vocabulary) and self._vocabulary[position].startswith(start):
            hits |= self._words[self._vocabulary[position]]
            position += 1
        return hits

    def words_of(self, issue_id: str) -> set[str]:
        return set(self._by_issue.get(issue_id, ()))
