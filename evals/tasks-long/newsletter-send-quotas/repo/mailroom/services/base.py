"""What every service shares: the store, the bus, the clock and the settings."""

from mailroom.clock import Clock
from mailroom.config import Settings
from mailroom.events import Bus, Event
from mailroom.store import Store


class Service:
    def __init__(self, store: Store, bus: Bus, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.settings = settings

    def emit(self, name: str, account_id: str, payload: dict) -> None:
        self.bus.publish(Event(name, account_id, payload))
