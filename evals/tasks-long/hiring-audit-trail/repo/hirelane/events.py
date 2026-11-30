"""The in-process event bus.

Services publish an Event after every change. `candidate_id` names the candidate the event
is about (if any), which is what the search index and the notifier go by.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

type Handler = Callable[["Event"], None]


@dataclass(frozen=True)
class Event:
    name: str
    record_id: str
    candidate_id: str | None = None
    data: dict = field(default_factory=dict)


class Bus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        """Call `handler` for every event called `name` ("*" for every event)."""
        self._handlers[name].append(handler)

    def publish(self, event: Event) -> None:
        for handler in [*self._handlers.get(event.name, ()), *self._handlers.get("*", ())]:
            handler(event)
