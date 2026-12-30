"""A budget can't hold a model whose price Zwans doesn't know, so it isn't called."""

import asyncio
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zwans.budget import Budget, unpriced
from zwans.cli.app import app
from zwans.config import Config
from zwans.events import UsageUpdated
from zwans.messages import TextBlock
from zwans.pricing import CostMeter
from zwans.providers.base import ModelResponse
from zwans.providers.catalog import register_prices
from zwans.providers.fake import FakeProvider
from zwans.runtime import open_session

UNKNOWN = "openrouter/some/unknown-model"


def answer(model: str) -> ModelResponse:
    return ModelResponse(
        content=[TextBlock(text="Hi.")], stop_reason="end_turn", model=model, input_tokens=10
    )


def test_what_a_budget_can_hold() -> None:
    register_prices(Config())
    assert unpriced("claude-haiku-5-5") is None
    assert unpriced("ollama/anything") is None  # free, on this machine
    assert unpriced("") is None
    why = unpriced(UNKNOWN) or ""
    assert "doesn't know what openrouter/some/unknown-model costs" in why
    assert 'Under [providers.openrouter] in config.toml, add prices = { "some/unknown' in why
    assert why.endswith("or take the budget off")


def test_a_budget_refuses_an_unknown_price_before_the_first_call() -> None:
    meter = CostMeter()
    assert Budget(meter, None, model=lambda: UNKNOWN).exceeded() is None
    assert "doesn't know" in (Budget(meter, 1.0, model=lambda: UNKNOWN).exceeded() or "")


def test_a_helper_with_an_unknown_price_stops_it_after_one_call() -> None:
    meter = CostMeter()
    old = Budget(meter, 1.0, model=lambda: "claude-haiku-5-5")
    assert old.exceeded() is None
    meter.unpriced_models.add(UNKNOWN)
    assert "doesn't know" in (old.exceeded() or "")
    # One a session used before the budget was set doesn't count against it.
    assert Budget(meter, 1.0, model=lambda: "claude-haiku-5-5").exceeded() is None


@pytest.mark.parametrize("budget", [None, 1.0])
def test_a_session_calls_it_only_without_a_budget(tmp_path: Path, budget: float | None) -> None:
    work = tmp_path / "work"
    work.mkdir()
    provider = FakeProvider([answer(UNKNOWN)])
    provider.set_model(UNKNOWN)
    config = Config(home=tmp_path / "home", budget=budget)
    opened = open_session(config, {}, workspace=work, make_provider=lambda config, model: provider)

    async def go() -> str:
        try:
            return await opened.session.send("Hi")
        finally:
            await opened.close()

    assert (asyncio.run(go()) == "end_turn") is (budget is None)
    assert len(provider.requests) == (1 if budget is None else 0)


def test_a_scripted_reply_that_used_nothing_is_no_unknown_price() -> None:
    meter = CostMeter()
    meter.on_event(UsageUpdated(model="scripted", input_tokens=0, output_tokens=0))
    assert not meter.unpriced_models
    meter.on_event(UsageUpdated(model="", input_tokens=5, output_tokens=0))
    assert meter.unpriced_models == {"unknown"}


def test_a_schedule_isnt_added_with_an_unknown_price(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("")
    env = {"ZWANS_HOME": str(tmp_path / "home"), "ZWANS_CONFIG": str(config)}
    add = ["schedule", "add", "0 9 * * *", "Go", "-w", str(tmp_path), "--model", UNKNOWN]
    refused = CliRunner().invoke(app, add, env=env)
    assert refused.exit_code == 2 and "doesn't know what" in refused.output
    assert not (tmp_path / "home" / "schedules.json").exists()


def test_an_eval_isnt_run_on_a_budget_with_an_unknown_price(tmp_path: Path) -> None:
    configs = tmp_path / "config.toml"
    configs.write_text(f'model = "{UNKNOWN}"\n')
    env = {"ZWANS_HOME": str(tmp_path / "home"), "ZWANS_CONFIG": str(configs)}
    refused = CliRunner().invoke(app, ["eval", "run", "--budget", "1"], env=env)
    assert refused.exit_code == 2 and "doesn't know what" in refused.output
