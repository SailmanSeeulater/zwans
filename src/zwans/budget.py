"""A spending cap for a session: once what it has cost reaches the cap, the next model call
doesn't happen and the turn ends with stop_reason "budget". The check comes before each
call, so the call that crosses the cap still finishes; a session goes over by at most one
call's cost. Raising the cap, or clearing it, lets the session carry on.

A model whose price isn't known would never reach a cap, so with one set it isn't called."""

from collections.abc import Callable
from dataclasses import dataclass, field

from zwans.pricing import CostMeter, price_of


def unpriced(model: str, fix: str = ", or take the budget off") -> str | None:
    """Why `model` can't be held to a budget, or None when its price is known. A model on
    this machine costs nothing, which is a price."""
    if not model or price_of(model) is not None:
        return None
    provider, slash, name = model.partition("/")
    way = "Use a model with a known price"
    if slash:
        way = (
            f'Under [providers.{provider}] in config.toml, add prices = {{ "{name}" = [input, '
            "output] }, in dollars per million tokens"
        )
    return f"Zwans doesn't know what {model} costs, so a budget can't stop it. {way}{fix}"


def parse_dollars(text: str) -> float | None:
    """ "$2", "2", "0.50" -> dollars; "off", "none" or "" -> None (no cap). Raises ValueError."""
    cleaned = text.strip().lower().lstrip("$").strip()
    if cleaned in ("", "off", "none", "no"):
        return None
    dollars = float(cleaned)
    if dollars < 0 or dollars != dollars:  # NaN isn't equal to itself
        raise ValueError(f"{text} isn't an amount of dollars.")
    return dollars


@dataclass
class Budget:
    meter: CostMeter
    dollars: float | None = None  # the most the session may cost, in all; None is no cap
    model: Callable[[], str] = str  # the model the next call would go to; "" isn't checked
    # Models already used with no known price: what they cost is past, and can't be told.
    past: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.past |= self.meter.unpriced_models

    @property
    def spent(self) -> float:
        return self.meter.session_dollars

    def left(self) -> float | None:
        return None if self.dollars is None else max(0.0, self.dollars - self.spent)

    def exceeded(self) -> str | None:
        """Why the next model call mustn't happen, or None while there's money left."""
        if self.dollars is None:
            return None
        if self.spent >= self.dollars:
            return f"${self.spent:.2f} of the ${self.dollars:.2f} budget spent"
        # A helper's model, as a subagent's, is only seen once it has been called.
        used = sorted(self.meter.unpriced_models - self.past)
        return unpriced(self.model()) or (unpriced(used[0]) if used else None)

    def describe(self) -> str:
        if self.dollars is None:
            return f"No budget; ${self.spent:.4f} spent so far."
        return f"${self.spent:.2f} of ${self.dollars:.2f} spent, ${self.left():.2f} left."
