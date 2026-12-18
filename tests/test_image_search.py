import asyncio
import base64
from pathlib import Path
from typing import Any

import httpx
import pytest

from zwans.config import Config, WebSearchConfig
from zwans.executor.local import LocalExecutor
from zwans.images import MAX_IMAGE_BYTES
from zwans.policy.engine import UNTRUSTED_OUTPUT
from zwans.providers.fake import FakeProvider
from zwans.runtime import open_session
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.image_search import ImageSearchInput, ImageSearchTool
from zwans.tools.web_pinned import PinnedTransport

PNG = b"\x89PNG\r\n\x1a\n" + b"p" * 40
JPEG = b"\xff\xd8\xff" + b"j" * 40
SEARXNG = WebSearchConfig(provider="searxng", url="http://localhost:8888/")


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(executor=LocalExecutor(tmp_path))


def web(found: list[dict[str, Any]], pictures: dict[str, httpx.Response]) -> httpx.MockTransport:
    """A search server that lists `found`, and the hosts its pictures are on: an address
    not among `pictures` answers 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "localhost":
            assert request.url.params["categories"] == "images"
            assert request.url.params["format"] == "json"
            return httpx.Response(200, json={"results": found})
        return pictures.get(str(request.url), httpx.Response(404))

    return httpx.MockTransport(handler)


def picture(data: bytes) -> httpx.Response:
    return httpx.Response(200, content=data)


def search(tool: ImageSearchTool, ctx: ToolContext, query: str = "a heron", count: int = 1) -> Any:
    return asyncio.run(tool.run(ImageSearchInput(query=query, count=count), ctx))


def shown(output: Any) -> list[bytes]:
    return [base64.b64decode(image.source.data) for image in output.images]


def test_the_pictures_found_come_back_with_the_page_each_is_on(ctx: ToolContext) -> None:
    found = [
        {"title": "A <b>grey</b> heron", "url": "https://birds.example/heron",
         "img_src": "https://img.example/heron.png"},
        {"title": "Heron in flight", "url": "https://wiki.example/Heron",
         "img_src": "//img.example/flight.jpg"},
        {"title": "A third", "url": "https://c.example", "img_src": "https://img.example/3.png"},
    ]  # fmt: skip
    pictures = {
        "https://img.example/heron.png": picture(PNG),
        "https://img.example/flight.jpg": picture(JPEG),  # the address had no scheme
        "https://img.example/3.png": picture(PNG),
    }
    tool = ImageSearchTool(SEARXNG, {}, web(found, pictures))

    output = search(tool, ctx, count=2)

    assert output.content == (
        "Showing the user 2 pictures for 'a heron', under this call:\n"
        "1. A grey heron\n   https://img.example/heron.png\n   from https://birds.example/heron\n"
        "2. Heron in flight\n   https://img.example/flight.jpg\n   from https://wiki.example/Heron"
    )
    assert shown(output) == [PNG, JPEG]
    assert [image.source.media_type for image in output.images] == ["image/png", "image/jpeg"]
    assert tool.host({}) == "localhost"  # what the policy judges the call by


def test_a_picture_that_cant_be_had_gives_way_to_its_thumbnail_or_the_next_one(
    ctx: ToolContext,
) -> None:
    found = [
        {"title": "Refused", "url": "https://a.example", "img_src": "https://a.example/a.png",
         "thumbnail_src": "https://thumbs.example/a"},
        {"title": "A web page", "url": "https://b.example", "img_src": "https://b.example/b"},
        {"title": "Too big", "url": "https://c.example", "img_src": "https://c.example/c.png",
         "thumbnail_src": "data:image/png;base64,AAAA"},
        {"title": "Fine", "url": "https://d.example", "img_src": "https://d.example/d.png"},
    ]  # fmt: skip
    pictures = {
        "https://a.example/a.png": httpx.Response(403),
        "https://thumbs.example/a": picture(JPEG),
        "https://b.example/b": httpx.Response(200, content=b"<html>Sign in to see it</html>"),
        "https://c.example/c.png": picture(PNG + b"x" * MAX_IMAGE_BYTES),
        "https://d.example/d.png": picture(PNG),
    }
    tool = ImageSearchTool(SEARXNG, {}, web(found, pictures))

    output = search(tool, ctx, count=2)

    assert shown(output) == [JPEG, PNG]  # the first one's thumbnail, then the fourth
    assert "1. Refused\n   https://a.example/a.png" in output.content
    assert "2. Fine\n   https://d.example/d.png" in output.content


def test_three_candidates_are_tried_for_each_picture_wanted(ctx: ToolContext) -> None:
    found = [
        {"title": f"n{n}", "url": f"https://p.example/{n}", "img_src": f"https://i.example/{n}"}
        for n in range(5)
    ]
    tool = ImageSearchTool(SEARXNG, {}, web(found, {"https://i.example/4": picture(PNG)}))

    output = search(tool, ctx)

    assert output.images == ()  # the fifth would have worked, but one picture tries three
    assert "none of the first 3 could be downloaded" in output.content
    assert "- n0: https://p.example/0" in output.content and "n3" not in output.content


def test_a_search_that_finds_no_pictures_says_so(ctx: ToolContext) -> None:
    tool = ImageSearchTool(SEARXNG, {}, web([{"title": "A page", "url": "https://a.example"}], {}))

    output = search(tool, ctx)

    assert (output.content, output.images) == ("No pictures found for 'a heron'.", ())


def test_with_brave_the_key_is_sent_and_its_results_are_read(ctx: ToolContext) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.search.brave.com":
            results = [
                {"title": "Heron", "url": "https://birds.example/heron",
                 "properties": {"url": "https://img.example/heron.png"},
                 "thumbnail": {"src": "https://thumbs.example/heron"}},
            ]  # fmt: skip
            return httpx.Response(200, json={"results": results})
        return picture(PNG)

    config = WebSearchConfig(provider="brave")
    tool = ImageSearchTool(config, {"BRAVE_API_KEY": "k-123"}, httpx.MockTransport(handler))

    output = search(tool, ctx, count=2)

    assert seen[0].url.path == "/res/v1/images/search"
    assert (seen[0].url.params["q"], seen[0].url.params["count"]) == ("a heron", "6")
    assert seen[0].headers["x-subscription-token"] == "k-123"
    assert "x-subscription-token" not in seen[1].headers  # the key stays with Brave
    assert shown(output) == [PNG] and "from https://birds.example/heron" in output.content


def test_a_search_server_that_is_off_is_named_as_for_web_search(ctx: ToolContext) -> None:
    def off(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("All connection attempts failed")

    tool = ImageSearchTool(SEARXNG, {}, httpx.MockTransport(off))

    with pytest.raises(ToolError, match="docker start searxng"):
        search(tool, ctx)


def test_a_picture_on_a_private_address_isnt_fetched(ctx: ToolContext) -> None:
    async def private(host: str) -> list[str]:
        return ["192.168.1.10"]

    found = [{"title": "Router", "url": "https://a.example", "img_src": "http://router.lan/x.png"}]
    pinned = PinnedTransport(private)

    class Routed(httpx.AsyncBaseTransport):
        """The search is asked of a fake server, and the picture of the real transport."""

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.host == "localhost":
                return httpx.Response(200, json={"results": found})
            return await pinned.handle_async_request(request)

    tool = ImageSearchTool(SEARXNG, {}, Routed())

    output = search(tool, ctx)

    assert output.images == () and "none of the first 1 could be downloaded" in output.content


def test_its_offered_with_web_search_to_claude_models_too_and_its_output_is_untrusted(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()
    config = Config(home=tmp_path / "home", web_search=SEARXNG)
    opened = open_session(
        config, {}, workspace=workspace, make_provider=lambda c, m: FakeProvider([])
    )
    try:
        (tool,) = [t for t in opened.session.tools if t.name == "ImageSearch"]
    finally:
        asyncio.run(opened.close())
    assert not getattr(tool, "local_web", False)  # so the router keeps it for Claude
    assert "ImageSearch" in UNTRUSTED_OUTPUT
