"""The in-process event bus.

Services publish an Event after every change: "site.added", "finding.closed" and so on.
The payload is the record as a row (or, for removals, the row as it was). The indexes and
the scoring service keep themselves current by listening.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

type Handler = Callable[["Event"], None]


@dataclass(frozen=True)
class Event:
    name: str
    payload: dict

    @property
    def kind(self) -> str:
        return self.name.split(".", 1)[0]

    @property
    def action(self) -> str:
        return self.name.split(".", 1)[1]


class Bus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        """Call `handler` for every event called `name`, "site.*" for a kind, "*" for all."""
        self._handlers[name].append(handler)

    def publish(self, event: Event) -> None:
        names = (event.name, f"{event.kind}.*", "*")
        for name in names:
            for handler in list(self._handlers.get(name, ())):
                handler(event)
