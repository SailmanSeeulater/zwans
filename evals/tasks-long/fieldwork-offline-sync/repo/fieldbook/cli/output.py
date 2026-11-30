"""Printing results: text for people, JSON with --json."""

import dataclasses
import json


def plain(value):
    """A record (or a list of them) as JSON-ready data."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {key: plain(item) for key, item in dataclasses.asdict(value).items()}
    if isinstance(value, list | tuple):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return value


def show(args, data, text: str) -> None:
    if args.json:
        print(json.dumps(plain(data), indent=2, ensure_ascii=False))
    else:
        print(text.rstrip("\n"))


def describe(record, fields: list[str]) -> str:
    lines = []
    for name in fields:
        value = getattr(record, name)
        if isinstance(value, list):
            value = ", ".join(str(item) for item in value)
        elif isinstance(value, dict):
            value = ", ".join(f"{key}={item}" for key, item in sorted(value.items()))
        lines.append(f"{name.replace('_', ' ')}: {'' if value is None else value}")
    return "\n".join(lines)
