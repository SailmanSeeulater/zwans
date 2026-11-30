from hirelane.clock import Clock
from hirelane.config import Settings
from hirelane.errors import NotFound
from hirelane.events import Bus, Event
from hirelane.store import Store


class Service:
    def __init__(self, store: Store, bus: Bus, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.settings = settings

    def publish(self, name: str, record_id: str, candidate_id: str | None = None, **data) -> None:
        self.bus.publish(Event(name, record_id, candidate_id, data))

    def row(self, table: str, record_id: str, kind: str) -> dict:
        row = self.store.get(table, record_id)
        if row is None:
            raise NotFound(kind, record_id)
        return row
