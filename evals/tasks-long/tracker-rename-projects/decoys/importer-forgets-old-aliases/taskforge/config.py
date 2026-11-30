"""Settings, from `taskforge.toml` next to the data file and the environment.

    undo_limit = 50
    default_workspace = "WEB"
    base_url = "https://tracker.example"
    stale_days = 14

TASKFORGE_WORKSPACE in the environment overrides `default_workspace`. The 2.x spellings,
`default_project` and TASKFORGE_PROJECT, still work; the first one set of
TASKFORGE_WORKSPACE, TASKFORGE_PROJECT, default_workspace, default_project wins.
"""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from taskforge.errors import InvalidValue


@dataclass
class Settings:
    undo_limit: int = 50
    default_workspace: str | None = None
    base_url: str = "https://tracker.example"
    stale_days: int = 14

    def issue_url(self, issue_id: str) -> str:
        return f"{self.base_url.rstrip('/')}/issues/{issue_id}"


def load_settings(path: Path | None, environ: Mapping[str, str] | None = None) -> Settings:
    environ = os.environ if environ is None else environ
    data: dict = {}
    if path is not None and path.is_file():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise InvalidValue(f"{path} is not valid TOML: {exc}") from None
    settings = Settings(
        undo_limit=int(data.get("undo_limit", 50)),
        default_workspace=data.get("default_workspace") or data.get("default_project") or None,
        base_url=str(data.get("base_url", Settings.base_url)),
        stale_days=int(data.get("stale_days", 14)),
    )
    for variable in ("TASKFORGE_WORKSPACE", "TASKFORGE_PROJECT"):
        if environ.get(variable):
            settings.default_workspace = environ[variable]
            break
    if settings.default_workspace:
        settings.default_workspace = settings.default_workspace.upper()
    return settings
