"""Running queries: the search index narrows things down, the rest is checked per issue."""

from taskforge.index.search import FACETS, SearchIndex
from taskforge.models import Issue
from taskforge.query import Query, matches, parse
from taskforge.store import Store


class Finder:
    def __init__(self, store: Store, index: SearchIndex) -> None:
        self.store = store
        self.index = index

    def find(self, text: str | Query) -> list[Issue]:
        """Issues matching the query, in id order (project key, then number)."""
        query = parse(text) if isinstance(text, str) else text
        candidates = set(self.store.keys("issues"))
        rest = []
        for term in query.terms:
            if term.field in FACETS and term.op == "=" and not term.negated:
                found: set[str] = set()
                for value in term.values:
                    found |= self.index.facet(term.field, value)
                candidates &= found
            else:
                rest.append(term)
        if query.words:
            candidates &= self.index.match_words(query.words)
        for word in query.excluded:
            candidates -= self.index.match_words([word], prefix_last=False)
        names = {row["id"]: row["name"] for row in self.store.rows("milestones")}
        issues = []
        for key in self.store.keys("issues"):
            if key not in candidates:
                continue
            issue = Issue.from_row(self.store.get("issues", key) or {})
            if all(matches(term, issue, names) for term in rest):
                issues.append(issue)
        return issues
