"""What every service shares: the store, the bus, the clock and the settings."""

from fieldbook import ids
from fieldbook.clock import Clock
from fieldbook.config import Settings
from fieldbook.errors import NotFound, ValidationError
from fieldbook.events import Bus, Event
from fieldbook.store import Store


class Service:
    table = ""

    def __init__(self, store: Store, bus: Bus, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.bus = bus
        self.clock = clock
        self.settings = settings

    def row(self, record_id: str, table: str | None = None) -> dict:
        table = table or self.table
        row = self.store.get(table, record_id)
        if row is None:
            raise NotFound(ids.KINDS[table], record_id)
        return row

    def emit(self, name: str, row: dict, **extra) -> None:
        self.bus.publish(Event(name, {**row, **extra}))

    @staticmethod
    def checked(function, *args):
        """Run a validating helper, turning its ValueError into a ValidationError."""
        try:
            return function(*args)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
