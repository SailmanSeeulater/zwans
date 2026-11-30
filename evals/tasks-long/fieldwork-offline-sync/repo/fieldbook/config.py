"""Settings that belong to the installation rather than the data: `fieldbook.toml`.

    undo_limit = 50          # how many steps back undo can go
    pass_mark = 80           # a score at or above this passes, in reports
    overdue_grace_days = 0   # an inspection is overdue this many days after its date

The file sits next to the data file and is optional.
"""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from fieldbook.errors import FieldbookError


@dataclass(frozen=True)
class Settings:
    undo_limit: int = 50
    pass_mark: int = 80
    overdue_grace_days: int = 0


def load_settings(path: Path) -> Settings:
    if not path.is_file():
        return Settings()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise FieldbookError(f"Can't read {path}: {exc}") from None
    known = {f.name: f.type for f in fields(Settings)}
    values = {}
    for key, value in data.items():
        if key not in known:
            raise FieldbookError(f"{path}: unknown setting {key!r}")
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise FieldbookError(f"{path}: {key} must be a whole number")
        values[key] = value
    return Settings(**values)
