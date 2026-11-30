"""What every service shares: the store, the event bus, the clock and the settings."""

from datetime import date

from shelfwise.clock import Clock
from shelfwise.models import DEFAULT_NAME, Policy
from shelfwise.events import Bus
from shelfwise.storage import Store


class Context:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.store = store
        self.clock = clock
        self.bus = Bus()

    def today(self) -> date:
        return self.clock.today()

    @property
    def settings(self) -> dict:
        return self.store.get("settings", "library") or {
            "id": "library",
            "name": DEFAULT_NAME,
            "policy": {},
        }

    def save_settings(self, settings: dict) -> None:
        self.store.put("settings", settings)

    @property
    def policy(self) -> Policy:
        return Policy.from_dict(self.settings.get("policy"))

    @property
    def library_name(self) -> str:
        return self.settings.get("name", DEFAULT_NAME)


class Service:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.bus = ctx.bus

    def today(self) -> date:
        return self.ctx.today()
