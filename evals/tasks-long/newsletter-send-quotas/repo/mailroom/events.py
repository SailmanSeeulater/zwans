"""The in-process event bus.

Services publish an Event after every change; the autoresponders, the notices and the
address index listen. `account_id` names the account the event belongs to.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

type Handler = Callable[["Event"], None]


@dataclass(frozen=True)
class Event:
    name: str
    account_id: str
    payload: dict


class Bus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)
        self.published: list[Event] = []

    def subscribe(self, name: str, handler: Handler) -> None:
        """Call `handler` for every event called `name` ("*" for every event)."""
        self._handlers[name].append(handler)

    def publish(self, event: Event) -> None:
        self.published.append(event)
        del self.published[:-200]
        for handler in [*self._handlers.get(event.name, ()), *self._handlers.get("*", ())]:
            handler(event)
