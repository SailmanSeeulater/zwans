"""Offering the hidden tools a message asks for by what it means."""

import asyncio
import json

import httpx

from zwans.providers.openai_compat import Endpoint, OpenAICompatProvider
from zwans.tools import meaning
from zwans.tools.meaning import Meaning

TOOLS = {"Logs": "Sum up a log file.", "Chart": "Draw a chart.", "Cron": "Explain a schedule."}
# What a text is about: logs, charts, schedules, ordinary work.
ABOUT = {
    "Sum up a log file.": [1.0, 0.0, 0.0, 0.0],
    "Draw a chart.": [0.0, 1.0, 0.0, 0.0],
    "Explain a schedule.": [0.0, 0.0, 1.0, 0.0],
    "Lots of errors last night, what kinds?": [0.9, 0.1, 0.0, 0.3],
    "Errors per hour, as a picture": [0.8, 0.9, 0.0, 0.1],
    "Fix the errors in the parser": [0.6, 0.0, 0.0, 0.8],
    "Thanks!": [0.3, 0.3, 0.3, 0.3],
}


class Model:
    def __init__(self, seconds: float = 0) -> None:
        self.read: list[str] = []
        self.seconds = seconds

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        await asyncio.sleep(self.seconds)
        plain = [text.split(": ", 1)[1] for text in texts]
        self.read += plain
        return [ABOUT.get(text, [0.0, 0.0, 0.0, 1.0]) for text in plain]


def asked(message: str, model: Model | None = None) -> list[str] | None:
    return asyncio.run(Meaning((model or Model()).embed).asked_for(message, TOOLS))


def test_the_nearest_tools_are_named_and_ordinary_work_names_none() -> None:
    assert asked("Lots of errors last night, what kinds?") == ["Logs"]
    assert asked("Errors per hour, as a picture") == ["Chart", "Logs"]
    assert asked("Fix the errors in the parser") == []  # nearer to ordinary work
    assert asked("Thanks!") == []  # near nothing


def test_descriptions_are_read_once() -> None:
    model = Model()

    async def twice() -> None:
        compare = Meaning(model.embed)
        await compare.asked_for("Thanks!", TOOLS)
        await compare.asked_for("Thanks!", TOOLS)

    asyncio.run(twice())

    assert model.read.count("Draw a chart.") == 1 and model.read.count("Thanks!") == 2


def test_no_model_or_a_slow_one_cant_tell() -> None:
    async def none(texts: list[str]) -> None:
        return None

    assert asyncio.run(Meaning(none).asked_for("Thanks!", TOOLS)) is None
    meaning.SECONDS, before = 0.01, meaning.SECONDS
    try:
        assert asked("Thanks!", Model(seconds=1)) is None
    finally:
        meaning.SECONDS = before


def test_a_server_without_the_model_is_asked_once() -> None:
    paths = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        paths.append((request.url.path, body["model"]))
        if body["model"] == "gone":
            return httpx.Response(404, json={"error": "model not found"})
        data = [{"index": i, "embedding": [i, 1]} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": data[::-1]})

    async def ask() -> list[object]:
        endpoint = Endpoint("ollama", "http://localhost:11434/v1")
        provider = OpenAICompatProvider(endpoint, "qwen", transport=httpx.MockTransport(answer))
        got = [await provider.embed(model, ["a", "b"]) for model in ("gone", "gone", "there")]
        await provider.aclose()
        return list(got)

    assert asyncio.run(ask()) == [None, None, [[0.0, 1.0], [1.0, 1.0]]]
    assert paths == [("/v1/embeddings", "gone"), ("/v1/embeddings", "there")]
