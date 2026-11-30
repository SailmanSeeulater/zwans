"""The pipeline board: for each job, the ids of its applications in each stage.

Kept in memory like the search index, rebuilt on open and kept current from the bus.
"""

from collections import defaultdict

from hirelane import ids, stages
from hirelane.events import Bus, Event
from hirelane.store import Store


class Board:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._cells: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        self._where: dict[str, tuple[str, str]] = {}

    def attach(self, bus: Bus) -> None:
        bus.subscribe("application.created", self._on_change)
        bus.subscribe("application.moved", self._on_change)

    def rebuild(self) -> None:
        self._cells.clear()
        self._where.clear()
        for row in self.store.rows("applications"):
            self._place(row)

    def column(self, job_id: str, stage: str) -> list[str]:
        return sorted(self._cells[job_id][stage], key=ids.sort_key)

    def counts(self, job_id: str) -> dict[str, int]:
        return {stage: len(self._cells[job_id][stage]) for stage in stages.STAGES}

    def _place(self, row: dict) -> None:
        old = self._where.pop(row["id"], None)
        if old is not None:
            self._cells[old[0]][old[1]].discard(row["id"])
        self._cells[row["job_id"]][row["stage"]].add(row["id"])
        self._where[row["id"]] = (row["job_id"], row["stage"])

    def _on_change(self, event: Event) -> None:
        row = self.store.get("applications", event.record_id)
        if row is not None:
            self._place(row)
