"""Filling in templates.

    Hello {{ name|default:"there" }}, you live in {{ field.city }}.
    {{ unsubscribe_url }}

A placeholder names a value from the context; `field.x` reads the subscriber's custom
field x. `|default:"..."` is used when the value is missing or empty, `|upper` and
`|lower` change case. Unknown names render as nothing.
"""

import re

_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][\w.]*)((?:\s*\|\s*[a-z]+(?::\"[^\"]*\")?)*)\s*\}\}")
_FILTER = re.compile(r"\|\s*([a-z]+)(?::\"([^\"]*)\")?")


def lookup(context: dict, name: str) -> str:
    value: object = context
    for part in name.split("."):
        if not isinstance(value, dict):
            return ""
        value = value.get(part, "")
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def apply_filters(value: str, filters: str) -> str:
    for name, argument in _FILTER.findall(filters):
        if name == "default" and not value:
            value = argument
        elif name == "upper":
            value = value.upper()
        elif name == "lower":
            value = value.lower()
    return value


def render(text: str, context: dict) -> str:
    def replace(match: re.Match) -> str:
        return apply_filters(lookup(context, match.group(1)), match.group(2) or "")

    return _PLACEHOLDER.sub(replace, text)


def placeholders(text: str) -> list[str]:
    return sorted({match.group(1) for match in _PLACEHOLDER.finditer(text)})
