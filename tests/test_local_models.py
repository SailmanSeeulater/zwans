"""A local model's kinds, whether it fits a machine, and which one to use."""

import asyncio
import json
from typing import Any

import httpx
import pytest

from zwans.config import Config
from zwans.machine import GB, Machine
from zwans.providers import local
from zwans.providers.catalog import list_all, pick_local
from zwans.providers.local import Details, fit, kinds_of, recommend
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
    assert pick.use is None and pick.why == "No model here can both call tools and fit in memory."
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
        ("coder", "instruct"), True, 18556701140, "30.5B", "Q4_K_M", 262144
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
