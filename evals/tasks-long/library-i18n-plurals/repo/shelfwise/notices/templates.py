"""The text of the notices sent to members.

A notice has a subject and a body. The body is made of parts separated by a blank line:
the greeting, the notice's own text, for a due-soon notice the list of items (one line
each), and the sign-off.
"""

from datetime import date

GREETING = "Hello {name},"
SIGNOFF = "Your library, {library}"
ITEM_DUE = "- {title} ({barcode}), due {due}"

SUBJECTS = {
    "welcome": "Welcome to {library}",
    "due_soon": "{count} items due soon",
    "overdue": "Overdue: {title}",
    "hold_ready": "Ready for pickup: {title}",
    "hold_expired": "Hold expired: {title}",
    "blocked": "Your card is blocked",
}

TEXTS = {
    "welcome": "Your card number is {card}. You can borrow up to {count} items at a time.",
    "due_soon": "These items are due back soon:",
    "overdue": "{title} ({barcode}) was due on {due} and is now {count} days overdue.",
    "hold_ready": "{title} is waiting for you at {branch} until {until}.",
    "hold_expired": "You didn't collect {title} by {until}, so your hold has expired.",
    "blocked": "You returned {title} {count} days late, so your card is blocked until {until}.",
}


def _fill(template: str, params: dict) -> str:
    shown = {
        key: value.isoformat() if isinstance(value, date) else value
        for key, value in params.items()
    }
    return template.format(**shown)


def render(kind: str, name: str, library: str, items: list[dict] | None = None, **params):
    """(subject, body) for a notice of `kind`."""
    subject = _fill(SUBJECTS[kind], {"library": library, **params})
    parts = [_fill(GREETING, {"name": name}), _fill(TEXTS[kind], {"library": library, **params})]
    if items:
        parts.append("\n".join(_fill(ITEM_DUE, item) for item in items))
    parts.append(_fill(SIGNOFF, {"library": library}))
    return subject, "\n\n".join(parts)
