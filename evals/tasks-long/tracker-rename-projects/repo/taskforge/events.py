"""The in-process event bus.

Services publish an Event after every change. The payload is exactly what a webhook for
that event carries; `project` names the project the event belongs to (None for events
that belong to none), which is what project-filtered webhook subscriptions go by.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

type Handler = Callable[["Event"], None]


@dataclass(frozen=True)
class Event:
    name: str
    payload: dict
    project: str | None = None
    issue_id: str | None = None


class Bus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        """Call `handler` for every event called `name` ("*" for every event)."""
        self._handlers[name].append(handler)

    def publish(self, event: Event) -> None:
        for handler in [*self._handlers.get(event.name, ()), *self._handlers.get("*", ())]:
            handler(event)
