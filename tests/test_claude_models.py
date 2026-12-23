import asyncio
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from zwans import pricing
from zwans.budget import Budget
from zwans.cli.commands import model_names
from zwans.config import Config
from zwans.events import UsageUpdated
from zwans.providers import claude_models
from zwans.providers.anthropic import EARLIER, TRAITS, Traits, traits_of
from zwans.providers.catalog import Listing, is_known, list_all, register_prices
from zwans.providers.claude_models import BUILT_IN, ClaudeModel, newest_first, usable

KEY = {"ANTHROPIC_API_KEY": "sk-test"}
OPUS_6 = ClaudeModel("claude-opus-6", "opus", "2027-03-01")


def claude(home: Path) -> Listing:
    return asyncio.run(list_all(Config(home=home), KEY, only="anthropic"))[0]


def answers(monkeypatch: pytest.MonkeyPatch, *models: ClaudeModel) -> list[int]:
    """Have Anthropic list `models`; the list returned grows by one each time it's asked."""
    asked: list[int] = []

    async def ask(*args: object) -> list[ClaudeModel]:
        asked.append(1)
        return list(models)

    monkeypatch.setattr(claude_models, "ask", ask)
    return asked


def test_the_newest_of_each_line_comes_first_and_the_rest_are_older() -> None:
    newest, older = newest_first(BUILT_IN)
    assert newest == [
        "claude-opus-5-6",
        "claude-fable-5-2",
        "claude-sonnet-5-6",
        "claude-haiku-5-5",
    ]
    assert older == ["claude-sonnet-5-5", "claude-opus-5-5"]


def test_a_new_line_and_a_model_of_no_line_are_listed_after_the_known_ones() -> None:
    new = [
        ClaudeModel("claude-epic-1", "epic", "2027-01-01"),
        ClaudeModel("claude-x", "", "2027-01-02"),
    ]
    newest, _ = newest_first([*BUILT_IN, *new])
    assert newest[:4] == newest_first(BUILT_IN)[0] and set(newest[4:]) == {
        "claude-epic-1",
        "claude-x",
    }


def test_a_new_model_shows_up_by_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert not is_known("claude-opus-6")
    asked = answers(monkeypatch, *BUILT_IN, OPUS_6)
    found = claude(tmp_path)
    assert found.models[0] == "claude-opus-6" and "claude-opus-5-6" in found.older
    assert is_known("claude-opus-6") and "claude-opus-6" in model_names()

    assert claude(tmp_path).models[0] == "claude-opus-6"
    assert len(asked) == 1  # the answer is good for an hour

    # A later start knows it from what was kept, before anything is listed.
    claude_models.LISTED.clear()
    register_prices(Config(home=tmp_path))
    assert is_known("claude-opus-6")


def test_an_old_answer_is_asked_again_and_stands_when_theres_no_new_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept = {"at": time.time() - 7_200, "models": [vars(OPUS_6)]}
    (tmp_path / "claude-models.json").write_text(json.dumps(kept))
    asked = answers(monkeypatch)  # offline
    assert claude(tmp_path).models == ["claude-opus-6"] and asked
    answers(monkeypatch, *BUILT_IN)
    assert claude(tmp_path).models[0] == "claude-opus-5-6"


@pytest.mark.parametrize("text", [None, "", "[]", '{"at": "x", "models": 3}', '{"models": [{}]}'])
def test_without_an_answer_the_built_in_models_are_listed(tmp_path: Path, text: str | None) -> None:
    if text is not None:
        (tmp_path / "claude-models.json").write_text(text)
    found = claude(tmp_path)
    assert (found.models, found.older) == newest_first(BUILT_IN) and found.ready


def test_without_a_key_nothing_is_asked(tmp_path: Path) -> None:
    listing = asyncio.run(list_all(Config(home=tmp_path), {}, only="anthropic"))[0]
    assert not listing.ready and "claude-opus-5-6" in listing.models


def info(name: str, lifecycle: str = "active", adaptive: bool = True, xhigh: bool = True) -> Any:
    def yes(supported: bool) -> SimpleNamespace:
        return SimpleNamespace(supported=supported)

    return SimpleNamespace(
        id=name,
        line="opus",
        lifecycle=lifecycle,
        created_at=datetime(2027, 3, 1, tzinfo=UTC),
        capabilities=SimpleNamespace(
            thinking=SimpleNamespace(types=SimpleNamespace(adaptive=yes(adaptive))),
            effort=SimpleNamespace(xhigh=yes(xhigh)),
        ),
    )


def test_only_models_zwans_can_drive_fully_are_offered() -> None:
    assert usable(info("claude-opus-6"))
    assert not usable(info("claude-opus-4-5", lifecycle="deprecated"))
    assert not usable(info("claude-opus-4-6", xhigh=False))
    assert not usable(info("claude-haiku-4-5", adaptive=False))
    assert not usable(info("someone-elses"))
    assert usable(SimpleNamespace(id="claude-opus-6"))  # an older library says no more than this


def test_a_new_model_counts_at_its_lines_dearest_price_so_a_budget_holds() -> None:
    assert pricing.listed("claude-opus-6") is None
    assert pricing.price_of("claude-opus-6") == pricing.PRICES["claude-opus-4-8"]
    dearest = max(price.output for price in pricing.PRICES.values())
    new_line = pricing.price_of("claude-epic-1")
    assert new_line is not None and new_line.output == dearest

    meter = pricing.CostMeter()
    meter.on_event(UsageUpdated(model="claude-opus-6", input_tokens=1_000_000, output_tokens=0))
    assert Budget(meter, 1.0).exceeded()
    assert "price guessed for claude-opus-6" in meter.summary()
    assert "price guessed" in pricing.CostMeter.restore(meter.snapshot()).summary()


def test_a_known_models_price_isnt_called_a_guess() -> None:
    meter = pricing.CostMeter()
    for model in ("claude-opus-5-6", "claude-haiku-4-5-20251001"):
        meter.on_event(UsageUpdated(model=model, input_tokens=10, output_tokens=10))
    assert "guessed" not in meter.summary()


def test_every_built_in_model_has_a_price() -> None:
    assert all(pricing.listed(model.id) for model in BUILT_IN)


def test_a_new_model_is_asked_like_the_current_one_of_its_line() -> None:
    assert traits_of("claude-opus-6") == Traits() == traits_of("claude-opus-5-6")
    assert traits_of("claude-haiku-6") == TRAITS["claude-haiku-5-5"]
    assert traits_of("claude-haiku-4-5-20251001") == TRAITS["claude-haiku-4-5"]
    assert traits_of("claude-opus-4-8") == EARLIER
