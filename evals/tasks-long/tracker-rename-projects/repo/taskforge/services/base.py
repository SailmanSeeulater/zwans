from taskforge.clock import Clock
from taskforge.config import Settings
from taskforge.events import Bus, Event
from taskforge.store import Store


class Service:
    def __init__(self, store: Store, bus: Bus, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.settings = settings

    def emit(self, name: str, payload: dict, project: str | None = None, issue_id=None) -> None:
        self.bus.publish(Event(name, payload, project, issue_id))
