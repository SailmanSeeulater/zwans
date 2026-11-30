"""The in-process event bus.

Services publish an event after every change ("loan.created", "hold.ready", ...). The
search index and the notice service listen; tests can too.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

type Handler = Callable[["Event"], None]


@dataclass(frozen=True)
class Event:
    name: str
    record_id: str
    data: dict = field(default_factory=dict)


class Bus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        """Call `handler` for every event called `name` ("*" for every event)."""
        self._handlers[name].append(handler)

    def publish(self, name: str, record_id: str, **data) -> None:
        event = Event(name, record_id, data)
        for handler in [*self._handlers.get(name, ()), *self._handlers.get("*", ())]:
            handler(event)
