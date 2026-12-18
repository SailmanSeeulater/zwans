"""What a model on this machine is, whether it fits here, and which one to use.

Three things, each as plain as it can be made:

- A model's kinds ("coder", "vision", "thinking", "instruct", "abliterated") come from what
  its server says it can do and from its name. A name is a hint, not a promise.
- Whether it fits is arithmetic on its size and this machine's memory: an estimate. A model
  that can't hold 32,000 tokens of conversation doesn't fit either, however small it is,
  since an agent's prompt and tools fill most of less.
- Its speed is measured, never guessed: `measure` runs a short prompt and reads what the
  server timed. A measurement is kept in Zwans's home and beats the arithmetic.
- The pick is the largest model here that can call tools and fits, since an agent can't work
  with a model that can't call tools. The list of models worth pulling is kept by hand.
"""

import asyncio
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from zwans.machine import GB, Machine, gigabytes
from zwans.providers.base import ProviderError
from zwans.providers.openai_compat import Endpoint

# In the order they're shown.
KINDS = ("coder", "vision", "thinking", "instruct", "abliterated", "uncensored", "embedding")
ABOUT_KINDS = {
    "coder": "trained for code",
    "vision": "reads images as well as text (multimodal)",
    "thinking": "reasons before it answers",
    "instruct": "tuned to follow instructions, rather than a base model",
    "abliterated": "its refusals were removed after training",
    "uncensored": "trained to refuse less",
    "embedding": "turns text into numbers for search, and can't chat",
}
FITS, TIGHT, SLOW, TOO_BIG = "fits", "tight", "slow", "too big"
SHORT = "short context"
# Tokens of conversation a model must hold to do agent work: Zwans's own prompt and tools
# take several thousand before the task starts, and a few files read take the rest.
FLOOR = 32_000
# Tokens a second under which waiting on a model gets in the way of working with it.
TARGET = 10.0
_ORDER = {FITS: 0, TIGHT: 1, SLOW: 2}


@dataclass(frozen=True)
class Details:
    """What's known of one model. Only Ollama says more than the name does."""

    kinds: tuple[str, ...] = ()
    tools: bool | None = None  # whether it can call tools; None when its server doesn't say
    size: int | None = None  # bytes on disk
    parameters: str = ""  # as "30.5B"
    quant: str = ""  # as "Q4_K_M"
    context: int | None = None  # the longest conversation it was built for, in tokens
    # "fits", "tight", "slow", "too big" or "short context"; "" when nothing is known
    fit: str = ""
    fit_note: str = ""
    digest: str = ""  # which build of the model this is, so a measurement of another is dropped
    speed: float | None = None  # tokens a second, measured here; None until it's measured
    served: int | None = None  # the context its server ran it with when it was measured
    on_gpu: float | None = None  # the share of it that was on the graphics side, 0 to 1

    @property
    def line(self) -> str:
        """All of it on one line, as "coder · tools · 30.5B Q4_K_M · 19 GB · fits"."""
        parts = list(self.kinds)
        if self.tools is not None and "embedding" not in self.kinds:
            parts.append("tools" if self.tools else "no tools")
        build = " ".join(part for part in (self.parameters, self.quant) if part)
        parts += [build] if build else []
        parts += [disk_size(self.size)] if self.size else []
        parts += [f"{rate(self.speed)} tok/s"] if self.speed else []
        parts += [self.fit] if self.fit else []
        return " · ".join(parts)


@dataclass(frozen=True)
class Suggestion:
    """A model worth pulling, with how it would fit here."""

    name: str  # as Ollama calls it
    size: int
    kinds: tuple[str, ...]
    fit: str = ""
    fit_note: str = ""


@dataclass(frozen=True)
class Pick:
    """Which local model to use here, and what else is worth getting."""

    use: str | None = None  # the full name of a model already here, or None
    why: str = ""
    pull: list[Suggestion] = field(default_factory=list)


# Models on ollama.com that can call tools, best first as far as that can be said: newer and
# larger before older and smaller. Sizes are the default tag's download, in GB, read from each
# model's page on CHECKED. A hand-kept list goes stale, so it's short and dated.
CHECKED = "2026-12-18"
CATALOG: tuple[tuple[str, float, tuple[str, ...]], ...] = (
    ("qwen3.5:122b", 81, ("vision", "thinking")),
    ("gpt-oss:120b", 65, ("thinking",)),
    ("qwen3.8:27b", 19, ("vision", "thinking")),
    ("qwen3-coder:30b", 19, ("coder",)),
    ("qwen3.6:35b", 23, ("vision", "thinking")),
    ("devstral:24b", 14, ("coder",)),
    ("gpt-oss:20b", 14, ("thinking",)),
    ("qwen2.5-coder:14b", 9.0, ("coder",)),
    ("qwen3.5:9b", 7.6, ("vision", "thinking")),
    ("qwen2.5-coder:7b", 4.7, ("coder",)),
    ("qwen3.5:4b", 4.0, ("vision", "thinking")),
    ("qwen2.5-coder:3b", 1.9, ("coder",)),
)


def disk_size(size: int) -> str:
    """A download's size as Ollama shows it, in decimal units: "19 GB", "4.7 GB", "274 MB"."""
    if size < 1e9:
        return f"{size / 1e6:.0f} MB"
    amount = size / 1e9
    return f"{amount:.0f} GB" if amount >= 10 else f"{amount:.1f} GB"


def kinds_of(
    model_id: str, capabilities: Iterable[str] = (), finetune: str = ""
) -> tuple[str, ...]:
    """A model's kinds, from what its server says it can do, its name, and what its file says
    it was tuned for."""
    can = set(capabilities)
    low = model_id.lower()
    words = [w for w in re.split(r"[^a-z0-9.]+", low) if w]
    tuned = finetune.lower()
    found = {
        "coder": any(w.startswith("code") or w.endswith("coder") or w == "devstral" for w in words),
        "vision": "vision" in can
        or any(
            w in ("vision", "vlm", "omni") or w.endswith("vl") or w.startswith("llava")
            for w in words
        ),
        "thinking": "thinking" in can
        or any(w in ("r1", "qwq", "thinking", "reasoning", "reasoner") for w in words),
        "instruct": "instruct" in tuned or any(w in ("instruct", "it") for w in words),
        "abliterated": "abliterat" in low or "abliterat" in tuned,
        "uncensored": "uncensored" in low or "uncensored" in tuned,
        "embedding": "embedding" in can or "embed" in low,
    }
    return tuple(kind for kind in KINDS if found[kind])


def needs(size: int) -> int:
    """About the memory a model takes to run: its file, a tenth more for the way it's laid
    out in memory, and 1.5 GB for a conversation of some 32,000 tokens."""
    return int(size * 1.1 + 1.5 * GB)


def fit(size: int | None, machine: Machine) -> tuple[str, str]:
    """Whether a model of this size runs well here, and why, as (verdict, note). An estimate."""
    if not size or not machine.memory:
        return "", ""
    need = needs(size)
    about = f"needs about {gigabytes(need)}"
    if machine.unified:
        # macOS lets the graphics side use roughly two-thirds to three-quarters of the memory.
        total = gigabytes(machine.memory)
        if need <= machine.memory * 0.75:
            return FITS, f"{about} of this machine's {total}"
        if need <= machine.memory * 0.9:
            return TIGHT, f"{about} of {total}: close other apps, and it may still swap"
        return TOO_BIG, f"{about}, and this machine has {total}"
    if machine.gpu_memory:
        card = gigabytes(machine.gpu_memory)
        if need <= machine.gpu_memory:
            return FITS, f"{about} of the graphics card's {card}"
        if need <= machine.gpu_memory + machine.memory * 0.5:
            return SLOW, f"{about}, more than the card's {card}, so part runs on the processor"
        return TOO_BIG, f"{about}: more than the card's {card} and half the RAM together"
    if need <= machine.memory * 0.6:
        return SLOW, f"{about} of RAM, and runs on the processor: no graphics card was found"
    return TOO_BIG, f"{about}, and this machine has {gigabytes(machine.memory)} of RAM"


def rate(speed: float) -> str:
    """Tokens a second as a number worth reading: "41", or "3.4" when it's that slow."""
    return f"{speed:.0f}" if speed >= 9.95 else f"{speed:.1f}"


def fitted(details: Details, machine: Machine) -> Details:
    """`details` with its verdict: what the arithmetic says, then what's known of its context,
    then what was measured, which wins where the two disagree."""
    verdict, note = fit(details.size, machine)
    if verdict == TOO_BIG:
        return replace(details, fit=verdict, fit_note=note)
    if details.context and details.context < FLOOR:
        short = f"holds {details.context:,} tokens of conversation, and agent work needs 32,000"
        return replace(details, fit=SHORT, fit_note=short)
    if details.served and details.served < FLOOR:
        short = (
            f"its server runs it with {details.served:,} tokens of context, and agent work "
            "needs 32,000: set OLLAMA_CONTEXT_LENGTH=32768, restart Ollama, and measure again"
        )
        return replace(details, fit=SHORT, fit_note=short)
    if details.speed is None:
        return replace(details, fit=verdict, fit_note=note)
    timed = f"measured at {rate(details.speed)} tokens a second"
    if details.on_gpu is not None and details.on_gpu < 0.99:
        timed += f", with {(1 - details.on_gpu) * 100:.0f}% of it on the processor"
    if details.speed < TARGET:
        return replace(details, fit=SLOW, fit_note=f"{timed}: under 10 is slow for agent work")
    if verdict in (SLOW, ""):
        return replace(details, fit=FITS, fit_note=timed)
    return replace(details, fit=verdict, fit_note=f"{note}; {timed}")


def _billions(details: Details) -> float:
    """A model's size in billions of parameters, from what it says or from its file."""
    match = re.fullmatch(r"([\d.]+)\s*([BMK])", details.parameters.strip().upper())
    if match:
        return float(match[1]) * {"B": 1.0, "M": 1e-3, "K": 1e-6}[match[2]]
    return (details.size or 0) / 0.6e9  # a 4-bit model is about 0.6 GB a billion


def recommend(installed: Mapping[str, Details], machine: Machine) -> Pick:
    """The local model to use for agent work here, and up to two more worth pulling.

    Among models that can call tools, one that fits beats one that's tight or slow, and then
    the larger wins, a coder counting as a quarter larger than it is. Size stands in for how
    capable a model is, which is roughly true within a generation and no more than that. A
    model measured under 10 tokens a second counts as slow, and one that can't hold 32,000
    tokens of conversation isn't considered at all."""
    usable = [
        (name, d)
        for name, d in installed.items()
        if d.tools and d.fit in _ORDER and "embedding" not in d.kinds
    ]
    usable.sort(
        key=lambda item: (
            _ORDER[item[1].fit],
            -_billions(item[1]) * (1.25 if "coder" in item[1].kinds else 1.0),
        )
    )
    use, why = None, ""
    if usable:
        use, best = usable[0]
        how = {FITS: "fits in memory", TIGHT: "only just fits", SLOW: "runs, slowly"}[best.fit]
        made = ", and it's trained for code" if "coder" in best.kinds else ""
        timed = f", at {rate(best.speed)} tokens a second" if best.speed else ""
        why = f"The largest model here that can call tools and {how}{timed}{made}."
    elif installed:
        why = "No model here can call tools, fit in memory and hold a long conversation."
    have = {name.partition("/")[2] for name in installed}
    have |= {f"{name}:latest" for name in have if ":" not in name}
    found: dict[str, list[Suggestion]] = {FITS: [], SLOW: [], TIGHT: []}
    for name, size_gb, kinds in CATALOG:
        size = int(size_gb * 1e9)
        verdict, note = fit(size, machine)
        if name in have or verdict not in found:
            continue
        if machine.disk_free is not None and size > machine.disk_free:
            continue
        found[verdict].append(Suggestion(name, size, kinds, verdict, note))
    pull = (found[FITS] + found[SLOW] + found[TIGHT])[:2] if machine.memory else []
    return Pick(use=use, why=why, pull=pull)


async def ollama(
    endpoint: Endpoint, timeout: float = 2.0, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, Details]:
    """What Ollama knows of each model it has, by the model's ID. Empty when it can't say:
    this is extra, and the list of models doesn't wait on it."""
    base = endpoint.base_url.rstrip("/").removesuffix("/v1")
    headers = {**endpoint.headers}
    if endpoint.api_key:
        headers["Authorization"] = f"Bearer {endpoint.api_key}"
    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=headers, transport=transport
        ) as client:
            listed = (await client.get(f"{base}/api/tags")).json().get("models", [])
            shown = await asyncio.gather(
                *(_show(client, base, str(m.get("name", ""))) for m in listed)
            )
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}
    return {
        str(m["name"]): _details(m, more)
        for m, more in zip(listed, shown, strict=True)
        if "name" in m
    }


async def _show(client: httpx.AsyncClient, base: str, name: str) -> dict[str, Any]:
    """One model's own page from Ollama: what its file says. {} if it won't say."""
    try:
        answer = (await client.post(f"{base}/api/show", json={"model": name})).json()
    except (httpx.HTTPError, ValueError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _details(listed: Mapping[str, Any], shown: Mapping[str, Any]) -> Details:
    about = listed.get("details") or shown.get("details") or {}
    info = shown.get("model_info") or {}
    # Older Ollama lists a model's abilities only on its own page.
    can = listed.get("capabilities") or shown.get("capabilities")
    context = about.get("context_length") or next(
        (v for k, v in info.items() if k.endswith(".context_length")), None
    )
    size = listed.get("size")
    return Details(
        kinds=kinds_of(
            str(listed.get("name", "")), can or (), str(info.get("general.finetune") or "")
        ),
        tools=("tools" in can) if can else None,
        size=size if isinstance(size, int) else None,
        parameters=str(about.get("parameter_size") or ""),
        quant=str(about.get("quantization_level") or ""),
        context=context if isinstance(context, int) else None,
        digest=str(listed.get("digest") or ""),
    )


@dataclass(frozen=True)
class Measured:
    """One model, timed on this machine."""

    speed: float  # tokens a second
    served: int | None = None  # the context its server ran it with
    on_gpu: float | None = None  # the share of it on the graphics side, 0 to 1


# Long enough to time, short enough to finish in seconds. A thinking model spends it
# thinking, which is generated at the same speed.
PROMPT = "Write a paragraph of about 120 words about the sea."
TOKENS = 96


async def measure(
    endpoint: Endpoint,
    model_id: str,
    timeout: float = 300.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Measured:
    """Time `model_id` on Ollama: run a short prompt and read how fast its tokens came, the
    context it was run with, and how much of it was on the graphics side. A model that wasn't
    loaded before is unloaded after, so timing several doesn't fill the memory. Raises
    ProviderError. With a short prompt this is the best case: a long conversation is slower."""
    base = endpoint.base_url.rstrip("/").removesuffix("/v1")
    headers = {**endpoint.headers}
    if endpoint.api_key:
        headers["Authorization"] = f"Bearer {endpoint.api_key}"

    async def loaded(client: httpx.AsyncClient) -> dict[str, Any]:
        try:
            running = (await client.get(f"{base}/api/ps")).json().get("models", [])
        except (httpx.HTTPError, ValueError, AttributeError):
            return {}
        found = (m for m in running if isinstance(m, dict) and m.get("name") == model_id)
        return next(found, {})

    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=headers, transport=transport
        ) as client:
            was_loaded = bool(await loaded(client))
            asked = {
                "model": model_id,
                "prompt": PROMPT,
                "stream": False,
                "options": {"num_predict": TOKENS, "temperature": 0},
            }
            response = await client.post(f"{base}/api/generate", json=asked)
            now = await loaded(client)
            if not was_loaded:
                await client.post(f"{base}/api/generate", json={"model": model_id, "keep_alive": 0})
    except httpx.HTTPError as exc:
        raise ProviderError(f"Couldn't time {model_id}: {exc!r}") from exc
    try:
        answer = response.json()
    except ValueError:
        answer = {}
    if response.status_code >= 400 or not isinstance(answer, dict):
        said = answer.get("error") if isinstance(answer, dict) else None
        raise ProviderError(f"Couldn't time {model_id}: {said or response.status_code}")
    count, took = answer.get("eval_count"), answer.get("eval_duration")
    if not isinstance(count, int) or not isinstance(took, int) or count < 8 or took <= 0:
        raise ProviderError(f"Couldn't time {model_id}: it wrote too little to time.")
    size, on_card, served = now.get("size"), now.get("size_vram"), now.get("context_length")
    share = on_card / size if isinstance(size, int) and isinstance(on_card, int) and size else None
    return Measured(
        speed=round(count / (took / 1e9), 1),
        served=served if isinstance(served, int) else None,
        on_gpu=round(min(share, 1.0), 2) if share is not None else None,
    )


def _file(home: Path) -> Path:
    return home / "measured.json"


def saved(home: Path) -> dict[str, dict[str, Any]]:
    """Every measurement kept in Zwans's home, by the model's full name. {} if there are none
    or the file can't be read: a measurement can always be made again."""
    try:
        found = json.loads(_file(home).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(found, dict):
        return {}
    return {name: entry for name, entry in found.items() if isinstance(entry, dict)}


def save(home: Path, name: str, digest: str, measured: Measured) -> None:
    """Keep a measurement of the model `name`, as the build `digest`."""
    kept = saved(home)
    kept[name] = {**asdict(measured), "digest": digest, "at": date.today().isoformat()}
    home.mkdir(parents=True, exist_ok=True)
    _file(home).write_text(json.dumps(kept, indent=2) + "\n")


def with_measured(details: Details, entry: Mapping[str, Any] | None) -> Details:
    """`details` with a kept measurement, if it's of the same build of the model."""
    if not entry or not details.digest or entry.get("digest") != details.digest:
        return details
    speed, served, on_gpu = entry.get("speed"), entry.get("served"), entry.get("on_gpu")
    if not isinstance(speed, (int, float)) or speed <= 0:
        return details
    return replace(
        details,
        speed=float(speed),
        served=served if isinstance(served, int) else None,
        on_gpu=float(on_gpu) if isinstance(on_gpu, (int, float)) else None,
    )
