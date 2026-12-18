"""A local model's kinds, whether it fits a machine, and which one to use."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from zwans.config import Config
from zwans.machine import GB, Machine
from zwans.providers import local
from zwans.providers.base import ProviderError
from zwans.providers.catalog import ModelError, list_all, measure_local, pick_local
from zwans.providers.local import Details, Measured, fit, fitted, kinds_of, recommend
from zwans.providers.openai_compat import Endpoint

MAC = Machine("macOS", "Apple M5", 10, 32 * GB, gpu="Apple M5", unified=True, disk_free=500 * GB)
SMALL_MAC = Machine("macOS", "Apple M2", 8, 8 * GB, gpu="Apple M2", unified=True)
PC = Machine("Linux", "Ryzen 9", 16, 64 * GB, gpu="RTX 4090", gpu_memory=24 * GB)
NO_CARD = Machine("Linux", "Core i5", 4, 16 * GB)


def gb(amount: float) -> int:
    return int(amount * 1e9)


@pytest.mark.parametrize(
    ("name", "capabilities", "finetune", "kinds"),
    [
        ("qwen3-coder:30b", ["completion", "tools"], "Instruct", ("coder", "instruct")),
        ("qwen2.5-coder:7b", [], "", ("coder",)),
        ("codellama:13b", [], "", ("coder",)),
        ("devstral:24b", [], "", ("coder",)),
        ("molmo3:8b", ["completion", "vision"], "", ("vision",)),
        ("llama3.2-vision:11b", [], "", ("vision",)),
        ("qwen2.5vl:7b", [], "", ("vision",)),
        ("llava:13b", [], "", ("vision",)),
        ("deepseek-r1:14b", [], "", ("thinking",)),
        ("bonsai-2:latest", ["vision", "tools", "thinking"], "", ("vision", "thinking")),
        ("gemma3:12b-it-qat", [], "", ("instruct",)),
        ("qcwind/qwen3-8b-instruct-Q4-K-M:latest", [], "", ("instruct",)),
        ("huihui_ai/qwen3-abliterated:8b", [], "", ("abliterated",)),
        ("llama2-uncensored:7b", [], "", ("uncensored",)),
        ("some-model:8b", [], "Abliterated-Instruct", ("instruct", "abliterated")),
        ("nomic-embed-text:latest", ["embedding"], "", ("embedding",)),
        # Nothing in the name says, so nothing is claimed.
        ("qwen2.5:latest", ["completion", "tools"], "", ()),
        ("mistral-small:24b", [], "", ()),
    ],
)
def test_kinds(name: str, capabilities: list[str], finetune: str, kinds: tuple[str, ...]) -> None:
    assert kinds_of(name, capabilities, finetune) == kinds


def test_a_model_fits_a_mac_by_its_share_of_the_shared_memory() -> None:
    assert fit(gb(18.6), MAC)[0] == "fits"  # qwen3-coder:30b
    assert fit(gb(23), MAC)[0] == "tight"  # qwen3.6:35b
    assert fit(gb(36), MAC)[0] == "too big"  # qwen4
    assert fit(gb(4.7), SMALL_MAC)[0] == "tight"
    assert fit(gb(1.9), SMALL_MAC)[0] == "fits"
    assert fit(gb(19), MAC)[1] == "needs about 21 GB of this machine's 32 GB"


def test_a_model_fits_a_graphics_card_or_spills_onto_the_processor() -> None:
    assert fit(gb(19), PC)[0] == "fits"
    verdict, note = fit(gb(23), PC)
    assert verdict == "slow" and "part runs on the processor" in note
    assert fit(gb(65), PC)[0] == "too big"


def test_without_a_card_a_model_runs_slowly_or_not_at_all() -> None:
    assert fit(gb(4.7), NO_CARD)[0] == "slow"
    assert fit(gb(14), NO_CARD)[0] == "too big"


def test_nothing_is_said_of_a_model_whose_size_is_unknown() -> None:
    assert fit(None, MAC) == ("", "")
    assert fit(gb(5), Machine("Linux", "", None, 0)) == ("", "")


def installed(**models: Details) -> dict[str, Details]:
    return {f"ollama/{name.replace('_', ':')}": local.fitted(d, MAC) for name, d in models.items()}


def test_the_pick_is_the_largest_model_that_calls_tools_and_fits() -> None:
    have = installed(
        small_coder=Details(("coder",), True, gb(4.7), "7.6B"),
        big_coder=Details(("coder",), True, gb(18.6), "30.5B"),
        no_tools=Details(("vision",), False, gb(20), "32B"),
        too_big=Details((), True, gb(36), "56B"),
        embedder=Details(("embedding",), None, gb(0.3), "137M"),
    )
    pick = recommend(have, MAC)
    assert pick.use == "ollama/big:coder"
    assert pick.why == (
        "The largest model here that can call tools and fits in memory, and it's trained for code."
    )


def test_a_coder_wins_over_a_slightly_larger_general_model_but_not_a_much_larger_one() -> None:
    coder = Details(("coder",), True, gb(9), "14B")
    assert recommend(installed(a=coder, b=Details((), True, gb(10), "16B")), MAC).use == "ollama/a"
    assert recommend(installed(a=coder, b=Details((), True, gb(18), "27B")), MAC).use == "ollama/b"


def test_a_model_that_fits_wins_over_a_larger_one_that_is_tight() -> None:
    have = installed(fits=Details((), True, gb(18), "27B"), tight=Details((), True, gb(23), "35B"))
    assert recommend(have, MAC).use == "ollama/fits"
    only = installed(tight=Details((), True, gb(23), "35B"))
    assert "only just fits" in recommend(only, MAC).why


def test_with_no_usable_model_it_says_so_and_still_suggests() -> None:
    pick = recommend(installed(chat=Details(("vision",), False, gb(7), "8B")), MAC)
    assert pick.use is None
    assert pick.why == "No model here can call tools, fit in memory and hold a long conversation."
    assert [s.name for s in pick.pull] == ["qwen3.8:27b", "qwen3-coder:30b"]
    assert recommend({}, MAC).why == ""


def test_suggestions_fit_the_machine_and_skip_what_is_already_here() -> None:
    have = installed(**{"qwen3-coder_30b": Details(("coder",), True, gb(18.6), "30.5B")})
    assert [s.name for s in recommend(have, MAC).pull] == ["qwen3.8:27b", "devstral:24b"]
    assert [s.name for s in recommend({}, SMALL_MAC).pull] == ["qwen3.5:4b", "qwen2.5-coder:3b"]
    big = Machine("macOS", "Apple M4 Max", 16, 128 * GB, gpu="M4 Max", unified=True)
    assert [s.name for s in recommend({}, big).pull] == ["qwen3.5:122b", "gpt-oss:120b"]
    assert all(s.fit == "fits" for s in recommend({}, big).pull)
    # A card takes what fits on it before what would spill off it.
    assert [(s.name, s.fit) for s in recommend({}, PC).pull] == [
        ("qwen3.8:27b", "fits"),
        ("qwen3-coder:30b", "fits"),
    ]
    assert all(s.fit == "slow" for s in recommend({}, NO_CARD).pull)


def test_nothing_is_suggested_that_the_disk_cannot_hold() -> None:
    full = Machine("macOS", "Apple M5", 10, 32 * GB, gpu="M5", unified=True, disk_free=gb(10))
    assert [s.name for s in recommend({}, full).pull] == ["qwen2.5-coder:14b", "qwen3.5:9b"]


def test_every_suggestion_names_a_model_once() -> None:
    names = [name for name, _, _ in local.CATALOG]
    assert len(names) == len(set(names)) and all(":" in name for name in names)


TAGS: dict[str, Any] = {
    "models": [
        {
            "name": "qwen3-coder:30b",
            "size": 18556701140,
            "digest": "abc",
            "details": {
                "parameter_size": "30.5B",
                "quantization_level": "Q4_K_M",
                "context_length": 262144,
            },
            "capabilities": ["completion", "tools"],
        },
        # An older Ollama: abilities only on the model's own page.
        {"name": "old:7b", "size": 4700000000, "details": {"parameter_size": "7B"}},
        {"name": "broken:1b", "size": "?"},
    ]
}
SHOWN: dict[str, dict[str, Any]] = {
    "qwen3-coder:30b": {"model_info": {"general.finetune": "Instruct"}},
    "old:7b": {
        "capabilities": ["completion", "vision"],
        "model_info": {"llama.context_length": 8192, "tokens": ["a"]},
    },
}


def ollama_server(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/tags":
        return httpx.Response(200, json=TAGS)
    if request.url.path == "/api/show":
        name = json.loads(request.content)["model"]
        return httpx.Response(200, json=SHOWN[name]) if name in SHOWN else httpx.Response(500)
    return httpx.Response(404)


def test_ollama_says_what_each_model_is() -> None:
    endpoint = Endpoint(name="ollama", base_url="http://localhost:11434/v1")
    found = asyncio.run(local.ollama(endpoint, transport=httpx.MockTransport(ollama_server)))
    assert found["qwen3-coder:30b"] == Details(
        ("coder", "instruct"), True, 18556701140, "30.5B", "Q4_K_M", 262144, digest="abc"
    )
    assert found["qwen3-coder:30b"].line == "coder · instruct · tools · 30.5B Q4_K_M · 19 GB"
    assert found["old:7b"] == Details(("vision",), False, 4700000000, "7B", "", 8192)
    assert found["broken:1b"] == Details()


def test_an_ollama_that_does_not_answer_says_nothing() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    endpoint = Endpoint(name="ollama", base_url="http://localhost:11434/v1")
    assert asyncio.run(local.ollama(endpoint, transport=httpx.MockTransport(refuse))) == {}
    garbled = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>"))
    assert asyncio.run(local.ollama(endpoint, transport=garbled)) == {}


def test_the_listing_carries_each_local_models_details(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_list(endpoint: Endpoint, timeout: float = 3.0) -> list[str]:
        if endpoint.name == "ollama":
            return ["qwen3-coder:30b", "plain:1b"]
        if endpoint.name == "lmstudio":
            return ["qwen2.5-coder-7b-instruct"]
        raise httpx.ConnectError("refused")

    async def fake_ollama(endpoint: Endpoint, timeout: float = 2.0) -> dict[str, Details]:
        return {"qwen3-coder:30b": Details(("coder",), True, gb(18.6), "30.5B", "Q4_K_M")}

    async def unreachable(endpoint: Endpoint, timeout: float = 3.0) -> list[str]:
        from zwans.providers.base import ProviderError

        try:
            return await fake_list(endpoint, timeout)
        except httpx.ConnectError as exc:
            raise ProviderError("refused") from exc

    monkeypatch.setattr("zwans.providers.catalog.list_models", unreachable)
    monkeypatch.setattr("zwans.providers.catalog.local.ollama", fake_ollama)
    listings = asyncio.run(list_all(Config(), {}, machine=MAC))
    by_name = {item.provider: item for item in listings}
    details = by_name["ollama"].details
    assert details["ollama/qwen3-coder:30b"].fit == "fits"
    assert details["ollama/qwen3-coder:30b"].line == "coder · tools · 30.5B Q4_K_M · 19 GB · fits"
    assert details["ollama/plain:1b"] == Details()
    # Another server says only the name, so only the name's kinds are known.
    assert by_name["lmstudio"].details == {
        "lmstudio/qwen2.5-coder-7b-instruct": Details(("coder", "instruct"))
    }
    assert by_name["anthropic"].details == {}
    assert pick_local(listings, MAC).use == "ollama/qwen3-coder:30b"


def test_a_model_that_cannot_hold_a_long_conversation_does_not_fit() -> None:
    small = fitted(Details((), True, gb(7.4), context=16384), MAC)
    assert small.fit == "short context"
    assert small.fit_note == "holds 16,384 tokens of conversation, and agent work needs 32,000"
    assert fitted(Details((), True, gb(4.7), context=32768), MAC).fit == "fits"
    assert fitted(Details((), True, gb(4.7)), MAC).fit == "fits"  # unknown isn't short
    # Too big for the memory is the first thing to say, whatever its context.
    assert fitted(Details((), True, gb(36), context=8192), MAC).fit == "too big"
    assert recommend(installed(a=Details((), True, gb(7.4), "8B", context=16384)), MAC).use is None


def test_a_server_that_runs_a_model_with_a_short_context_is_told_how_to_fix_it() -> None:
    timed = fitted(Details((), True, gb(4.7), context=131072, speed=40.0, served=4096), MAC)
    assert timed.fit == "short context"
    assert "runs it with 4,096 tokens" in timed.fit_note
    assert "OLLAMA_CONTEXT_LENGTH=32768" in timed.fit_note


def test_a_measured_speed_beats_the_arithmetic() -> None:
    fast = fitted(Details((), True, gb(18.6), speed=51.9, served=32768, on_gpu=1.0), MAC)
    assert fast.fit == "fits"
    assert fast.fit_note == (
        "needs about 21 GB of this machine's 32 GB; measured at 52 tokens a second"
    )
    assert fast.line == "tools · 19 GB · 52 tok/s · fits"
    slow = fitted(Details((), True, gb(18.6), speed=3.44, on_gpu=0.6), MAC)
    assert slow.fit == "slow" and slow.line == "tools · 19 GB · 3.4 tok/s · slow"
    assert slow.fit_note == (
        "measured at 3.4 tokens a second, with 40% of it on the processor: "
        "under 10 is slow for agent work"
    )
    # The arithmetic expected a crawl on a machine with no card; the clock says otherwise.
    assert fit(gb(1.9), NO_CARD)[0] == "slow"
    quick = fitted(Details((), True, gb(1.9), speed=14.0), NO_CARD)
    assert quick.fit == "fits" and quick.fit_note == "measured at 14 tokens a second"
    # Tight is about memory, which a good speed doesn't change.
    assert fitted(Details((), True, gb(23), speed=30.0), MAC).fit == "tight"


def test_the_pick_passes_over_a_model_measured_as_slow() -> None:
    have = installed(
        big=Details((), True, gb(18), "27B", speed=4.0),
        small=Details((), True, gb(4.7), "7B", speed=26.0),
    )
    pick = recommend(have, MAC)
    assert pick.use == "ollama/small"
    assert pick.why == (
        "The largest model here that can call tools and fits in memory, at 26 tokens a second."
    )


def timing_server(
    loaded_before: bool, answer: dict[str, Any], status: int = 200
) -> tuple[httpx.MockTransport, list[dict[str, Any]]]:
    """An Ollama that runs one model, with what it was asked to generate."""
    asked: list[dict[str, Any]] = []
    state = {"loaded": loaded_before}
    running = {"name": "m:1b", "size": 1000, "size_vram": 750, "context_length": 32768}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [running] if state["loaded"] else []})
        body = json.loads(request.content)
        asked.append(body)
        if body.get("keep_alive") == 0:
            state["loaded"] = False
            return httpx.Response(200, json={"done": True})
        state["loaded"] = status == 200
        return httpx.Response(status, json=answer)

    return httpx.MockTransport(handle), asked


ENDPOINT = Endpoint(name="ollama", base_url="http://localhost:11434/v1")
TIMED = {"eval_count": 96, "eval_duration": 2_000_000_000}


def test_a_model_is_timed_with_a_short_prompt_then_unloaded() -> None:
    transport, asked = timing_server(False, TIMED)
    found = asyncio.run(local.measure(ENDPOINT, "m:1b", transport=transport))
    assert found == Measured(speed=48.0, served=32768, on_gpu=0.75)
    assert asked[0]["model"] == "m:1b" and asked[0]["options"]["num_predict"] == 96
    assert asked[1] == {"model": "m:1b", "keep_alive": 0}


def test_a_model_that_was_already_loaded_is_left_loaded() -> None:
    transport, asked = timing_server(True, TIMED)
    asyncio.run(local.measure(ENDPOINT, "m:1b", transport=transport))
    assert len(asked) == 1


def test_a_model_that_cannot_be_timed_says_why() -> None:
    transport, _ = timing_server(False, {"error": "model 'm:1b' not found"}, status=404)
    with pytest.raises(ProviderError, match="model 'm:1b' not found"):
        asyncio.run(local.measure(ENDPOINT, "m:1b", transport=transport))
    transport, _ = timing_server(False, {"eval_count": 2, "eval_duration": 5})
    with pytest.raises(ProviderError, match="too little to time"):
        asyncio.run(local.measure(ENDPOINT, "m:1b", transport=transport))

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError, match="Couldn't time m:1b"):
        asyncio.run(local.measure(ENDPOINT, "m:1b", transport=httpx.MockTransport(refuse)))


def test_a_measurement_is_kept_and_dropped_when_the_model_changes(tmp_path: Path) -> None:
    assert local.saved(tmp_path) == {}
    local.save(tmp_path / "home", "ollama/m:1b", "abc", Measured(48.0, 32768, 1.0))
    local.save(tmp_path / "home", "ollama/n:2b", "def", Measured(12.5))
    kept = local.saved(tmp_path / "home")
    assert set(kept) == {"ollama/m:1b", "ollama/n:2b"} and kept["ollama/m:1b"]["speed"] == 48.0
    same = local.with_measured(Details(digest="abc"), kept["ollama/m:1b"])
    assert (same.speed, same.served, same.on_gpu) == (48.0, 32768, 1.0)
    # Pulled again since: it's another build, and the old timing says nothing of it.
    assert local.with_measured(Details(digest="new"), kept["ollama/m:1b"]).speed is None
    assert local.with_measured(Details(), {"speed": 9.0, "digest": ""}).speed is None
    assert local.with_measured(Details(digest="abc"), None).speed is None
    (tmp_path / "home" / "measured.json").write_text("not json")
    assert local.saved(tmp_path / "home") == {}
    (tmp_path / "home" / "measured.json").write_text("[1, 2]")
    assert local.saved(tmp_path / "home") == {}


def test_timing_a_model_keeps_the_result_for_the_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_measure(endpoint: Endpoint, model_id: str) -> Measured:
        assert endpoint.name == "ollama" and model_id == "qwen3-coder:30b"
        return Measured(51.9, 32768, 1.0)

    async def fake_list(endpoint: Endpoint, timeout: float = 3.0) -> list[str]:
        if endpoint.name == "ollama":
            return ["qwen3-coder:30b"]
        raise ProviderError("refused")

    async def fake_ollama(endpoint: Endpoint, timeout: float = 2.0) -> dict[str, Details]:
        return {"qwen3-coder:30b": Details(("coder",), True, gb(18.6), "30.5B", digest="abc")}

    monkeypatch.setattr("zwans.providers.catalog.local.measure", fake_measure)
    monkeypatch.setattr("zwans.providers.catalog.list_models", fake_list)
    monkeypatch.setattr("zwans.providers.catalog.local.ollama", fake_ollama)
    config = Config(home=tmp_path)
    name = "ollama/qwen3-coder:30b"
    assert asyncio.run(measure_local(config, {}, name, "abc")).speed == 51.9
    listings = asyncio.run(list_all(config, {}, machine=MAC))
    details = next(item for item in listings if item.provider == "ollama").details[name]
    assert (
        details.speed == 51.9 and details.line == "coder · tools · 30.5B · 19 GB · 52 tok/s · fits"
    )
    assert "at 52 tokens a second" in pick_local(listings, MAC).why
    with pytest.raises(ModelError, match="Only Ollama's models can be timed"):
        asyncio.run(measure_local(config, {}, "lmstudio/some-model", ""))
