"""The text of the notices sent to members, in the member's language.

A notice has a subject (`notice.<kind>.subject`) and a body. The body is made of parts
separated by a blank line: the greeting (`notice.greeting`), the notice's own text
(`notice.<kind>.body`), for a due-soon notice the list of items (`notice.item_due`, one
line each), and the sign-off (`notice.signoff`).
"""

from shelfwise.i18n import message


def render(
    kind: str, language: str, name: str, library: str, items: list[dict] | None = None, **params
):
    """(subject, body) for a notice of `kind`, in `language`."""
    params = {"library": library, **params}
    subject = message(language, f"notice.{kind}.subject", **params)
    parts = [
        message(language, "notice.greeting", name=name),
        message(language, f"notice.{kind}.body", **params),
    ]
    if items:
        parts.append("\n".join(message(language, "notice.item_due", **item) for item in items))
    parts.append(message(language, "notice.signoff", library=library))
    return subject, "\n\n".join(parts)
