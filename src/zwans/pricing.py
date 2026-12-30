"""API prices, used to show what a turn and a session cost."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Self

from zwans.events import Event, TurnStarted, UsageUpdated
from zwans.web import SEARCH_DOLLARS


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float
    cache_write: float  # writing a 5-minute cache entry
    cache_read: float


PRICES: dict[str, Price] = {
    "claude-opus-5-6": Price(input=4, output=20, cache_write=5, cache_read=0.20),
    "claude-opus-5-5": Price(input=4, output=20, cache_write=5, cache_read=0.20),
    "claude-sonnet-5-6": Price(input=2, output=10, cache_write=2.5, cache_read=0.10),
    "claude-sonnet-5-5": Price(input=2, output=10, cache_write=2.5, cache_read=0.10),
    # For prompts up to 100K tokens; longer ones cost 5x, which this doesn't model.
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
    "claude-haiku-4-5": Price(input=1, output=5, cache_write=1.25, cache_read=0.10),
    "claude-fable-5-2": Price(input=8, output=40, cache_write=10, cache_read=0.20),
    "claude-fable-5-1": Price(input=10, output=50, cache_write=12.5, cache_read=0.25),
    "claude-fable-5": Price(input=10, output=50, cache_write=12.5, cache_read=1),
    "claude-sonnet-5": Price(input=2, output=10, cache_write=2.5, cache_read=0.20),
    "claude-sonnet-4-6": Price(input=3, output=15, cache_write=3.75, cache_read=0.30),
    "claude-opus-4-7": Price(input=5, output=25, cache_write=6.25, cache_read=0.50),
    "claude-opus-4-6": Price(input=5, output=25, cache_write=6.25, cache_read=0.50),
    # Models a refused request can fall back to.
    "claude-opus-5": Price(input=5, output=25, cache_write=6.25, cache_read=0.50),
    "claude-opus-4-8": Price(input=5, output=25, cache_write=6.25, cache_read=0.50),
}


# Other models' prices, from the config, by full name ("together/<model>"); and providers
# whose models run on this machine, which cost nothing. Filled in by providers/catalog.py.
EXTRA_PRICES: dict[str, Price] = {}
FREE_PROVIDERS: set[str] = set()
FREE = Price(input=0, output=0, cache_write=0, cache_read=0)

DATED_ID = re.compile(r"-\d{8}$")
CLAUDE_LINE = re.compile(r"^claude-([a-z]+)-\d")


def listed(model: str) -> Price | None:
    """The model's own price, if it's known."""
    # Older models answer with a dated ID, such as claude-haiku-4-5-20251001.
    return PRICES.get(model) or PRICES.get(DATED_ID.sub("", model)) or EXTRA_PRICES.get(model)


def line_of(model: str) -> str:
    """ "opus" from "claude-opus-5-6"; "" when the name isn't like that."""
    found = CLAUDE_LINE.match(model)
    return found[1] if found else ""


def guessed(model: str) -> Price | None:
    """A stand-in for a Claude model newer than this list: the dearest of its line, or of them
    all for a new line. Without one it would count as free, and a budget would never stop it."""
    line = line_of(model)
    if not line:
        return None
    same = [price for name, price in PRICES.items() if line_of(name) == line]
    return max(same or PRICES.values(), key=lambda price: price.output)


def price_of(model: str) -> Price | None:
    found = listed(model)
    if found is None and model.partition("/")[0] in FREE_PROVIDERS:
        return FREE
    return found or guessed(model)


def cost(usage: UsageUpdated) -> float | None:
    """Dollars for one model call, or None when the model's price isn't known."""
    price = price_of(usage.model)
    if price is None:
        return None
    total = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_write_tokens * price.cache_write
        + usage.cache_read_tokens * price.cache_read
    )
    return total / 1_000_000 + usage.web_searches * SEARCH_DOLLARS


class CostMeter:
    """Adds up tokens and dollars from the event stream, per turn and for the session."""

    def __init__(self) -> None:
        self.turn_dollars = 0.0
        self.session_dollars = 0.0
        self.input_tokens = 0  # sent at the full input price
        self.cache_write_tokens = 0
        self.cache_read_tokens = 0
        self.output_tokens = 0
        self.unpriced_models: set[str] = set()
        self.guessed_models: set[str] = set()  # counted at another model's price

    def on_event(self, event: Event) -> None:
        if isinstance(event, TurnStarted):
            self.turn_dollars = 0.0
        elif isinstance(event, UsageUpdated):
            self.input_tokens += event.input_tokens
            self.cache_write_tokens += event.cache_write_tokens
            self.cache_read_tokens += event.cache_read_tokens
            self.output_tokens += event.output_tokens
            dollars = cost(event)
            if dollars is None:
                # A scripted reply says it used nothing, which costs nothing at any price.
                if event.input_tokens or event.output_tokens or event.cache_read_tokens:
                    self.unpriced_models.add(event.model or "unknown")
            else:
                self.turn_dollars += dollars
                self.session_dollars += dollars
                if line_of(event.model) and listed(event.model) is None:
                    self.guessed_models.add(event.model)

    def snapshot(self) -> dict[str, Any]:
        """The session totals, for saving."""
        return {
            "dollars": self.session_dollars,
            "input_tokens": self.input_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "output_tokens": self.output_tokens,
            "unpriced_models": sorted(self.unpriced_models),
            "guessed_models": sorted(self.guessed_models),
        }

    @classmethod
    def restore(cls, saved: Mapping[str, Any]) -> Self:
        meter = cls()
        meter.session_dollars = float(saved.get("dollars", 0.0))
        meter.input_tokens = int(saved.get("input_tokens", 0))
        meter.cache_write_tokens = int(saved.get("cache_write_tokens", 0))
        meter.cache_read_tokens = int(saved.get("cache_read_tokens", 0))
        meter.output_tokens = int(saved.get("output_tokens", 0))
        meter.unpriced_models = set(saved.get("unpriced_models", []))
        meter.guessed_models = set(saved.get("guessed_models", []))
        return meter

    @property
    def sent_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens

    @property
    def cache_hit_rate(self) -> float:
        """The share of input tokens that were read from the prompt cache."""
        return self.cache_read_tokens / self.sent_tokens if self.sent_tokens else 0.0

    def summary(self) -> str:
        text = (
            f"${self.session_dollars:.4f} ({self.sent_tokens:,} input tokens, "
            f"{self.cache_hit_rate:.0%} from cache; {self.output_tokens:,} output tokens)"
        )
        if self.unpriced_models:
            text += f"; no price known for {', '.join(sorted(self.unpriced_models))}"
        if self.guessed_models:
            text += f"; price guessed for {', '.join(sorted(self.guessed_models))}"
        return text
