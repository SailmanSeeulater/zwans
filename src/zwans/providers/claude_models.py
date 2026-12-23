"""Which Claude models there are, asked of Anthropic so a new one shows up by itself.

The Models API lists what the account can use, for free. The answer is kept in Zwans's home
for an hour. Without one (offline, no key, an old library) the last answer stands, or the
models below, as they were when this was written.
"""

import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from zwans.config import Config, ConfigError, load_credential

FRESH = 3_600.0  # seconds before asking again
# The order the lines are listed in; one that isn't here comes after them.
LINES = ("opus", "fable", "sonnet", "haiku")


@dataclass(frozen=True)
class ClaudeModel:
    id: str
    line: str  # "opus", "sonnet", ...; "" when it belongs to none
    released: str  # as "2026-12-21"


BUILT_IN = (
    ClaudeModel("claude-opus-5-6", "opus", "2026-12-21"),
    ClaudeModel("claude-sonnet-5-6", "sonnet", "2026-12-21"),
    ClaudeModel("claude-fable-5-2", "fable", "2026-11-09"),
    ClaudeModel("claude-haiku-5-5", "haiku", "2026-10-07"),
    ClaudeModel("claude-sonnet-5-5", "sonnet", "2026-09-28"),
    ClaudeModel("claude-opus-5-5", "opus", "2026-09-21"),
)
# Models Anthropic has listed, so /model takes their names. Filled in as answers are read.
LISTED: set[str] = set()


def newest_first(models: Sequence[ClaudeModel]) -> tuple[list[str], list[str]]:
    """(the newest model of each line, the older ones newest first), by ID."""
    ordered = sorted(models, key=lambda m: m.released, reverse=True)
    newest: dict[str, ClaudeModel] = {}
    for model in ordered:
        newest.setdefault(model.line or model.id, model)
    rank = {line: place for place, line in enumerate(LINES)}
    first = sorted(newest.values(), key=lambda m: rank.get(m.line, len(LINES)))
    return [m.id for m in first], [m.id for m in ordered if m not in first]


def saved(home: Path) -> tuple[list[ClaudeModel], float]:
    """The last answer kept in Zwans's home, and when it came. ([], 0) without one."""
    try:
        found = json.loads(_file(home).read_text(encoding="utf-8"))
        models = [
            ClaudeModel(str(m["id"]), str(m["line"]), str(m["released"])) for m in found["models"]
        ]
        at = float(found["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return [], 0.0
    LISTED.update(m.id for m in models)
    return models, at


async def current(config: Config, env: Mapping[str, str], timeout: float) -> Sequence[ClaudeModel]:
    """The models to offer: Anthropic's answer, at most an hour old, or the best there is."""
    kept, at = saved(config.home)
    if kept and 0 <= time.time() - at < FRESH:
        return kept
    try:
        found = await ask(config, env, timeout)
    except ConfigError:  # no key
        found = []
    if not found:
        return kept or BUILT_IN
    LISTED.update(m.id for m in found)
    try:
        config.home.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"at": time.time(), "models": [asdict(m) for m in found]}, indent=2)
        _file(config.home).write_text(text + "\n", encoding="utf-8")
    except OSError:
        pass  # asked again next time
    return found


async def ask(config: Config, env: Mapping[str, str], timeout: float) -> list[ClaudeModel]:
    """Anthropic's list, without the models Zwans can't drive fully. [] if it can't be had."""
    credential = load_credential(config, env)
    # Loaded here because it's most of Zwans's start-up time (see router.py).
    import anthropic

    from zwans.providers.anthropic import OAUTH_BETA

    client = (
        anthropic.AsyncAnthropic(api_key=credential.token, max_retries=0, timeout=timeout)
        if credential.mode == "api_key"
        else anthropic.AsyncAnthropic(auth_token=credential.token, max_retries=0, timeout=timeout)
    )
    headers = {"anthropic-beta": OAUTH_BETA} if credential.mode == "subscription" else None
    try:
        async with client:
            return [
                ClaudeModel(
                    m.id, str(getattr(m, "line", None) or ""), m.created_at.date().isoformat()
                )
                async for m in client.models.list(limit=100, extra_headers=headers)
                if usable(m)
            ]
    except (anthropic.AnthropicError, ValueError, AttributeError, TypeError):
        return []


def usable(model: Any) -> bool:
    """Whether to offer it: not on its way out, and able to think at every effort level Zwans
    can ask for. The rest still work by name, at the levels they have."""
    if not model.id.startswith("claude-"):
        return False
    if (getattr(model, "lifecycle", None) or "active") != "active":
        return False
    can = getattr(model, "capabilities", None)
    if can is None:
        return True  # it doesn't say, so let the person decide
    effort = getattr(can.effort, "xhigh", None)
    return bool(can.thinking.types.adaptive.supported and effort and effort.supported)


def _file(home: Path) -> Path:
    return home / "claude-models.json"
