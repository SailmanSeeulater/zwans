"""Settings, with defaults that suit a small hiring team. An optional hirelane.toml next to
the data file can change them:

    [hirelane]
    undo_limit = 50
    stale_days = 30
    reminder_hours = 24
    sender = "recruiting@example.com"
"""

import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

from hirelane.errors import InvalidValue


@dataclass(frozen=True)
class Settings:
    undo_limit: int = 50
    stale_days: int = 30
    reminder_hours: int = 24
    max_attempts: int = 5
    sender: str = "recruiting@example.com"
    company: str = "Example Ltd"


def load_settings(path: Path | None) -> Settings:
    settings = Settings()
    if path is None or not path.exists():
        return settings
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8")).get("hirelane", {})
    except tomllib.TOMLDecodeError as exc:
        raise InvalidValue(f"{path}: {exc}") from None
    defaults = {f.name: getattr(settings, f.name) for f in fields(Settings)}
    changes = {}
    for key, value in data.items():
        if key not in defaults:
            raise InvalidValue(f"{path}: unknown setting {key!r}")
        expected = type(defaults[key])
        if not isinstance(value, expected) or isinstance(value, bool):
            raise InvalidValue(f"{path}: {key} must be {expected.__name__}")
        changes[key] = value
    settings = replace(settings, **changes)
    if settings.undo_limit < 1 or settings.stale_days < 1 or settings.max_attempts < 1:
        raise InvalidValue(f"{path}: limits must be at least 1")
    return settings
