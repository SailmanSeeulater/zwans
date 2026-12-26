"""The model's markdown as lines, laid out by rich.

Rich's styles carry only names here (such as "md.strong"), which the theme gives colours to
when the line is drawn, so a finished reply is laid out once for each width and never again.
Fenced code is cut out first and drawn by itself: it has a shade of its own, keeps its spaces
exactly, and can be copied with a click.
"""

import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import ClassVar

from rich import box
from rich.console import Console, ConsoleOptions, JustifyMethod, RenderResult
from rich.markdown import (
    BlockQuote,
    CodeBlock,
    Heading,
    HorizontalRule,
    Markdown,
    MarkdownElement,
    TableElement,
)
from rich.segment import Segment
from rich.style import Style
from rich.table import Table
from rich.theme import Theme

from zwans.cli.render import heal
from zwans.cli.tui.code import coloured
from zwans.cli.tui.text import Action, Hit, Line, Span, clean, fold, length, width, wrap

FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})\s*([^\s`]*)[^`]*$")

type Copier = Callable[[str], Action]  # makes the click that copies a piece of code


def _named(*names: str) -> Style:
    return Style(meta=dict.fromkeys(names, True))


THEME = Theme(
    {
        "markdown.strong": _named("md.strong"),
        "markdown.em": _named("md.em"),
        "markdown.emph": _named("md.em"),
        "markdown.s": _named("md.strike"),
        "markdown.code": _named("md.code"),
        "markdown.block_quote": _named("md.quote"),
        "markdown.item.bullet": _named("quiet"),
        "markdown.item.number": _named("quiet"),
        "markdown.hr": _named("edge"),
        "markdown.link": _named("md.link"),
        "markdown.link_url": _named("md.link"),
        "markdown.h1": _named("md.h"),
        "markdown.h2": _named("md.h"),
        "markdown.h3": _named("md.h"),
        "markdown.h4": _named("md.h"),
        "markdown.h5": _named("md.em"),
        "markdown.h6": _named("md.em"),
        "markdown.table.border": _named("edge"),
        "markdown.table.header": _named("md.strong"),
    }
)


class _Heading(Heading):
    LEVEL_ALIGN: ClassVar[dict[str, JustifyMethod]] = {f"h{n}": "left" for n in range(1, 7)}

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        text = self.text.copy()
        text.justify = "left"
        yield text


class _Rule(HorizontalRule):
    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield Segment("─" * options.max_width, console.get_style("markdown.hr"))
        yield Segment.line()


class _Code(CodeBlock):
    """Code inside a list or a quote: a fence of its own is drawn by `_code`."""

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for row in coloured(str(self.text).rstrip(), self.lexer_name):
            for piece in fold(row, options.max_width):
                for style, text in piece:
                    names = ["code", *(name.removeprefix("class:") for name in style.split())]
                    yield Segment(text, _named(*names))
                yield Segment.line()


class _Quote(BlockQuote):
    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        room = options.update(width=max(options.max_width - 2, 1))
        for line in console.render_lines(self.elements, room, style=self.style):
            yield Segment("│ ", _named("edge"))
            yield from line
            yield Segment.line()


class _Table(TableElement):
    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        table = Table(
            box=box.SIMPLE_HEAD, pad_edge=False, show_edge=False, style="markdown.table.border"
        )
        if self.header is not None and self.header.row is not None:
            for column in self.header.row.cells:
                heading = column.content.copy()
                heading.stylize("markdown.table.header")
                table.add_column(heading, justify=column.justify)
        if self.body is not None:
            for row in self.body.rows:
                table.add_row(*(element.content for element in row.cells))
        yield table


class _Markdown(Markdown):
    elements: ClassVar[dict[str, type[MarkdownElement]]] = {
        **Markdown.elements,
        "heading_open": _Heading,
        "hr": _Rule,
        "fence": _Code,
        "code_block": _Code,
        "blockquote_open": _Quote,
        "table_open": _Table,
    }


@lru_cache(maxsize=1)
def _console() -> Console:
    return Console(
        file=io.StringIO(),
        force_terminal=True,
        legacy_windows=False,
        color_system="truecolor",
        theme=THEME,
        highlight=False,
        width=80,
    )


@lru_cache(maxsize=4096)
def _classes(style: Style) -> str:
    return " ".join(f"class:{name}" for name in style.meta)


@dataclass(frozen=True)
class Fence:
    """A piece of code in a reply."""

    language: str
    source: str


def split(text: str) -> list[str | Fence]:
    """Markdown as its words and its fenced code, in order. A fence still being written goes
    to the end."""
    parts: list[str | Fence] = []
    words: list[str] = []
    code: list[str] | None = None
    mark = language = indent = ""
    for line in text.split("\n"):
        if code is None:
            found = FENCE.match(line)
            if found:
                if any(word.strip() for word in words):
                    parts.append("\n".join(words))
                words, code = [], []
                indent, mark, language = found[1], found[2], found[3]
            else:
                words.append(line)
        elif line.strip().startswith(mark) and not line.strip().strip(mark[0]):
            parts.append(Fence(language, "\n".join(code)))
            code = None
        else:
            code.append(line[len(indent) :] if line.startswith(indent) else line.lstrip())
    if code is not None:
        parts.append(Fence(language, "\n".join(code)))
    elif any(word.strip() for word in words):
        parts.append("\n".join(words))
    return parts


def healed(text: str) -> str:
    """Markdown cut off where it's being written, made to look as it will once finished."""
    return heal(text)


def draw(text: str, room: int, copy: Copier | None = None) -> list[Line]:
    """Markdown as lines `room` cells wide."""
    lines: list[Line] = []
    for part in split(text):
        if lines and lines[-1].spans:
            lines.append(Line([]))
        lines += _code(part, room, copy) if isinstance(part, Fence) else _words(part, room)
    while lines and not lines[-1].text.strip() and not lines[-1].fill:
        lines.pop()
    return lines


def _code(fence: Fence, room: int, copy: Copier | None) -> list[Line]:
    shade = "class:code"
    rows = coloured(clean(fence.source).strip("\n"), clean(fence.language))
    lines: list[Line] = []
    for row in rows:
        for piece in fold(row, max(room - 4, 8)):
            inner = [(f"{shade} {style}".strip(), text) for style, text in piece]
            lines.append(Line([(shade, "  "), *inner], fill=shade))
    if copy is not None and fence.source.strip():
        said = "copy"
        if length(lines[0].spans) + len(said) + 4 <= room:
            gap = room - length(lines[0].spans) - len(said) - 2
            lines[0].spans += [(shade, " " * gap), (f"{shade} class:quiet", said)]
            start = room - len(said) - 2
            lines[0].hits = (Hit(start, start + len(said), copy(fence.source)),)
    return lines


def _words(text: str, room: int) -> list[Line]:
    console = _console()
    options = console.options.update(width=room, height=None)
    # An entity such as &#x202E; is only decoded by the parser, so what comes out is cleaned
    # again, and laid out again when that made it longer.
    markdown = _Markdown(clean(text), hyperlinks=False, justify="left")
    out: list[Line] = []
    for row in console.render_lines(markdown, options, pad=False):
        spans: list[Span] = []
        for segment in row:
            if segment.control or not segment.text:
                continue
            style = _classes(segment.style) if segment.style is not None else ""
            spans.append((style, clean(segment.text.replace("\n", " "))))
        while spans and not spans[-1][1].strip() and "code" not in spans[-1][0]:
            spans.pop()
        blank = not any(piece.strip() for _, piece in spans)
        if blank and (not out or not out[-1].spans):
            continue  # one blank line between blocks is enough
        if spans and sum(width(piece) for _, piece in spans) > room:
            out += [Line(piece) for piece in wrap(spans, room)]
        else:
            out.append(Line([] if blank else spans))
    return out
