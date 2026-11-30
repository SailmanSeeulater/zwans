"""Settings, read from mailroom.toml next to the data file when there is one.

undo_limit = 50
base_url = "https://mail.example"
secret = "change me"
soft_bounce_limit = 3
bounce_alert_rate = 0.05
"""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from mailroom.errors import StoreError


@dataclass
class Settings:
    undo_limit: int = 50
    base_url: str = "https://mail.example"
    secret: str = "mailroom-dev-secret"
    soft_bounce_limit: int = 3
    bounce_alert_rate: float = 0.05


def load_settings(path: Path) -> Settings:
    if not path.is_file():
        return Settings()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise StoreError(f"Can't read {path}: {exc}") from None
    known = {field.name for field in fields(Settings)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise StoreError(f"{path}: unknown settings {', '.join(unknown)}.")
    return Settings(**data)
