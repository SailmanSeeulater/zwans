"""Settings, read from fixit.toml next to the data file when there is one.

    [sla]
    emergency = 4      # hours from the order's creation to its deadline
    high = 24
    normal = 72
    low = 168

    [fixit]
    undo_limit = 50
    warn_fraction = 0.25   # warn when this share of the SLA time is left
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from fixit.errors import StoreError

DEFAULT_SLA = {"emergency": 4, "high": 24, "normal": 72, "low": 168}


@dataclass
class Settings:
    sla_hours: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_SLA))
    undo_limit: int = 50
    warn_fraction: float = 0.25
    retry_seconds: tuple[int, ...] = (60, 300, 1800, 7200)


def load_settings(path: Path) -> Settings:
    settings = Settings()
    if not path.exists():
        return settings
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise StoreError(f"Can't read {path}: {exc}") from None
    for priority, hours in data.get("sla", {}).items():
        if priority in settings.sla_hours:
            settings.sla_hours[priority] = float(hours)
    section = data.get("fixit", {})
    settings.undo_limit = int(section.get("undo_limit", settings.undo_limit))
    settings.warn_fraction = float(section.get("warn_fraction", settings.warn_fraction))
    return settings
