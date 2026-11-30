"""The plans an account can be on, and the limits each one advertises.

    subscribers         how many subscribers the account may keep
    messages            how many messages it may send in a calendar month
    api_per_minute      how many API requests one key may make in a minute

None means no limit. An account can override any of them (Account.limits).
"""

from mailroom.errors import Invalid

PLANS: dict[str, dict[str, int | None]] = {
    "free": {"subscribers": 250, "messages": 1_000, "api_per_minute": 30},
    "starter": {"subscribers": 2_500, "messages": 20_000, "api_per_minute": 120},
    "pro": {"subscribers": None, "messages": 200_000, "api_per_minute": 600},
}

LIMITS = ("subscribers", "messages", "api_per_minute")

DEFAULT_PLAN = "free"


def check_plan(plan: str) -> str:
    if plan not in PLANS:
        raise Invalid(f"No plan {plan!r} (plans: {', '.join(PLANS)}).")
    return plan


def plan_limits(plan: str) -> dict[str, int | None]:
    return dict(PLANS[check_plan(plan)])


def effective_limits(plan: str, overrides: dict) -> dict[str, int | None]:
    """The plan's limits, with the account's own overrides in their place."""
    limits = plan_limits(plan)
    for name, value in overrides.items():
        if name in limits:
            limits[name] = value
    return limits


def check_limit(name: str, value: int | None) -> int | None:
    if name not in LIMITS:
        raise Invalid(f"No limit {name!r} (limits: {', '.join(LIMITS)}).")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Invalid(f"A limit is a whole number of 0 or more, not {value!r}.")
    return value


def describe(limit: int | None) -> str:
    return "unlimited" if limit is None else f"{limit:,}"
