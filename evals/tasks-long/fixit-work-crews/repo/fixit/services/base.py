from fixit.clock import Clock
from fixit.config import Settings
from fixit.events import Bus, Event
from fixit.store import Store


class Service:
    def __init__(self, store: Store, bus: Bus, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.settings = settings

    def publish(self, name: str, payload: dict, technician_ids=()) -> None:
        about = tuple(dict.fromkeys(tid for tid in technician_ids if tid))
        self.bus.publish(Event(name, payload, about))
