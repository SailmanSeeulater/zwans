"""The ImageSearch tool: find pictures on the web and show them in the chat.

"Show me a picture of X" is more than a web search: a search returns pages, and a page's
picture is one more address the person would have to open themselves. This asks the search
service the config already names ([web_search]: a SearXNG server, or Brave's API) for
pictures, downloads the first few that can be had, and returns them with the call's result.
The web UI shows a result's pictures under the call, and a model that reads images sees them
too, so it can say what it found. The terminal can't draw them, so there the person gets
their addresses.

A search service lists more pictures than can be fetched: hosts refuse programs, links are
dead, and some formats (AVIF, SVG) aren't ones the model's API takes. So three candidates
are tried for each picture wanted, all at once, each by its own address and then by the
search service's thumbnail of it, and the first ones that came through, in the service's
order, are shown.

The pictures' hosts are whatever the search found, so each download goes only to public
addresses (web_pinned.py), as WebFetch's do. The policy judges the call by the search
service's host, as it does WebSearch. Unlike WebSearch it's offered to Claude models too,
whose own web search finds pages and not pictures. What comes back is untrusted content, as a
page would be.
"""

import asyncio
import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, Field

from zwans.config import WebSearchConfig
from zwans.images import MAX_IMAGE_BYTES, ImageError, image_block
from zwans.messages import ImageBlock
from zwans.tools.base import ToolContext, ToolOutput
from zwans.tools.web_local import USER_AGENT, ask_search
from zwans.tools.web_page import host_of
from zwans.tools.web_pinned import PinnedTransport, Resolver, resolve

BRAVE_IMAGES = "https://api.search.brave.com/res/v1/images/search"
MOST = 4  # pictures one call may show
TRIES = 3  # candidates downloaded for each picture wanted
TIMEOUT = 10.0  # seconds for one picture, which is worth less of a wait than a page
MAX_REDIRECTS = 5
TITLE_CHARS = 120


class ImageSearchInput(BaseModel):
    query: str = Field(
        min_length=1,
        description="What to find pictures of. Be exact: a person's full name and what "
        "they're known for, a product's make and model.",
    )
    count: int = Field(default=1, ge=1, le=MOST, description="How many pictures to show.")


@dataclass(frozen=True)
class Found:
    """A picture the search service listed."""

    title: str
    page: str  # the page it's on
    image: str  # its own address
    thumbnail: str  # the search service's small copy of it, or ""


class ImageSearchTool:
    name = "ImageSearch"
    description = (
        "Find pictures on the web and show them to the user in the chat. Use it when the "
        "user asks to see something: a person, a place, a product, a diagram. If you don't "
        "know who or what they mean, search the web first, then search pictures with an "
        "exact query. The pictures appear under this call, each with the page it came from, "
        "and you see them too if you can read images; don't repeat them as Markdown image "
        "links. Say which page each is from, and that a search's pictures can be of the "
        "wrong person or thing."
    )
    input_model = ImageSearchInput
    read_only = False

    def __init__(
        self,
        config: WebSearchConfig,
        env: Mapping[str, str],
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve,
    ) -> None:
        self.config = config
        self.key = env.get(config.api_key_env, "").strip()
        # In tests, both the search and the pictures are asked of this instead of the network.
        self.transport = transport
        self.resolver = resolver

    @property
    def endpoint(self) -> str:
        if self.config.provider == "brave":
            return BRAVE_IMAGES
        return f"{(self.config.url or '').rstrip('/')}/search"

    def host(self, args: dict[str, Any]) -> str:
        return host_of(self.endpoint)

    async def run(self, args: ImageSearchInput, ctx: ToolContext) -> ToolOutput:
        params: dict[str, str | int] = {"q": args.query}
        if self.config.provider == "brave":
            params["count"] = args.count * TRIES
        else:
            params["categories"] = "images"
        data = await ask_search(self.config, self.key, self.endpoint, params, self.transport)
        found = _found(data, self.config.provider)
        if not found:
            return ToolOutput(content=f"No pictures found for {args.query!r}.")
        tried = found[: args.count * TRIES]
        got = [pair for pair in await self._download(tried) if pair is not None][: args.count]
        if not got:
            listed = "\n".join(f"- {item.title or '(untitled)'}: {item.page}" for item in tried)
            return ToolOutput(
                content=f"Found pictures for {args.query!r}, but none of the first "
                f"{len(tried)} could be downloaded, so nothing is shown. The pages they're "
                f"on:\n{listed}"
            )
        lines = [
            f"{n}. {item.title or '(untitled)'}\n   {item.image}\n   from {item.page}"
            for n, (item, _) in enumerate(got, 1)
        ]
        count = "1 picture" if len(got) == 1 else f"{len(got)} pictures"
        head = f"Showing the user {count} for {args.query!r}, under this call:"
        return ToolOutput(
            content="\n".join([head, *lines]), images=tuple(image for _, image in got)
        )

    async def _download(self, found: list[Found]) -> list[tuple[Found, ImageBlock] | None]:
        transport = self.transport or PinnedTransport(self.resolver)
        headers = {"User-Agent": USER_AGENT, "Accept": "image/*"}
        async with httpx.AsyncClient(
            transport=transport,
            timeout=TIMEOUT,
            headers=headers,
            follow_redirects=True,
            max_redirects=MAX_REDIRECTS,
        ) as client:
            return list(await asyncio.gather(*(self._picture(client, item) for item in found)))

    async def _picture(
        self, client: httpx.AsyncClient, item: Found
    ) -> tuple[Found, ImageBlock] | None:
        """The picture itself, or the search service's thumbnail when it can't be had."""
        for url in (item.image, item.thumbnail):
            data = await _bytes(client, url) if url else None
            if data is None:
                continue
            try:
                return item, image_block(data, url)
            except ImageError:  # not a picture after all, or a format the API doesn't take
                continue
        return None


async def _bytes(client: httpx.AsyncClient, url: str) -> bytes | None:
    """What's at `url`, or None when it can't be fetched or is too big to be a picture the
    model's API takes."""
    try:
        async with client.stream("GET", url) as reply:
            if reply.status_code >= 400:
                return None
            parts: list[bytes] = []
            size = 0
            async for chunk in reply.aiter_bytes():
                parts.append(chunk)
                size += len(chunk)
                if size > MAX_IMAGE_BYTES:
                    return None
            return b"".join(parts)
    except (httpx.HTTPError, httpx.InvalidURL, OSError):
        # A private address is among these: the pinned transport refuses to connect to one.
        return None


def _found(data: object, provider: str) -> list[Found]:
    """The pictures a search service listed, whichever one answered."""
    items = data.get("results") if isinstance(data, dict) else None
    found = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        if provider == "brave":
            image = _inner(item.get("properties"), "url")
            thumbnail = _inner(item.get("thumbnail"), "src")
        else:
            image, thumbnail = _address(item.get("img_src")), _address(item.get("thumbnail_src"))
        if image or thumbnail:
            page = _address(item.get("url")) or image or thumbnail
            found.append(Found(_plain(item.get("title")), page, image or thumbnail, thumbnail))
    return found


def _inner(value: object, key: str) -> str:
    return _address(value.get(key)) if isinstance(value, dict) else ""


def _address(value: object) -> str:
    """An http(s) address as a search service gave it, or "" for anything else: SearXNG
    passes on addresses without a scheme (//host/path), and thumbnails as data: URIs."""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if url.startswith("//"):
        url = f"https:{url}"
    return url if url.startswith(("http://", "https://")) else ""


def _plain(value: object) -> str:
    """A title without markup, on one line and not too long to list."""
    if not isinstance(value, str):
        return ""
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", "", value)).split())
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1] + "…"
