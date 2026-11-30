"""Label counts over open and closed issues, in memory, rebuilt on open and kept current
from the event bus."""

from collections import Counter

from taskforge.events import Bus, Event
from taskforge.store import Store


class LabelIndex:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._labels: dict[str, list[str]] = {}

    def attach(self, bus: Bus) -> None:
        bus.subscribe("issue.created", self.on_issue)
        bus.subscribe("issue.updated", self.on_issue)

    def rebuild(self) -> None:
        self._labels = {row["id"]: list(row["labels"]) for row in self.store.rows("issues")}

    def on_issue(self, event: Event) -> None:
        if event.issue_id is None:
            return
        row = self.store.get("issues", event.issue_id)
        if row is None:
            self._labels.pop(event.issue_id, None)
        else:
            self._labels[event.issue_id] = list(row["labels"])

    def counts(self) -> dict[str, int]:
        counter = Counter(label for labels in self._labels.values() for label in labels)
        return dict(sorted(counter.items()))

    def issues_with(self, label: str) -> list[str]:
        return sorted(issue for issue, labels in self._labels.items() if label in labels)
