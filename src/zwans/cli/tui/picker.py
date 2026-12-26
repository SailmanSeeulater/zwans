"""One list to choose from, docked above the input line, which filters it. The palette, the
sessions, the models, the themes and what to copy are all this."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from zwans.cli.tui.pane import Row
from zwans.cli.tui.text import Action, Line, Span, clean, clip, length, sides, width


@dataclass
class Item:
    label: str
    choose: Action
    detail: str = ""  # said quietly after the label
    right: str = ""  # at the end of the row, as when a session was last used
    group: str = ""
    mark: str = ""  # such as "●" for the one in use
    peek: Action | None = None  # when it's moved to, as a theme is tried on
    words: str = ""  # also found by these


@dataclass
class Picker:
    title: str
    items: list[Item]
    closed: Action | None = None  # when nothing was chosen, to put back what a peek changed
    empty: str = "Nothing matches."
    at: int = 0
    query: str = ""
    top: int = 0
    shown: list[Item] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.shown = list(self.items)

    def filter(self, query: str) -> None:
        """Keep the items with every word of `query`, those whose label starts with it first."""
        self.query = query
        words = query.lower().split()

        def rank(item: Item) -> int:
            label = item.label.lower().lstrip("/")
            first = words[0].lstrip("/") if words else ""
            return 0 if label.startswith(first) else 1 if first in label else 2

        if not words:
            self.shown = list(self.items)
        else:
            found = [
                item
                for item in self.items
                if all(
                    word in f"{item.label} {item.detail} {item.group} {item.words}".lower()
                    for word in words
                )
            ]
            self.shown = sorted(found, key=rank)
        self.at = 0
        self.top = 0
        self._peek()

    def replace(self, items: list[Item]) -> None:
        """New items, as when a slow list has come in, staying on the one that was chosen."""
        now = self.shown[self.at].label if self.shown else ""
        self.items = items
        query, self.query = self.query, ""
        words = query.lower().split()
        self.shown = [i for i in items if all(w in f"{i.label} {i.detail}".lower() for w in words)]
        self.query = query
        self.at = next((n for n, item in enumerate(self.shown) if item.label == now), 0)

    def move(self, by: int) -> None:
        if self.shown:
            self.at = (self.at + by) % len(self.shown)
            self._peek()

    def go(self, index: int) -> None:
        if self.shown:
            self.at = max(0, min(index, len(self.shown) - 1))
            self._peek()

    def _peek(self) -> None:
        if self.shown and (peek := self.shown[self.at].peek) is not None:
            peek()

    def height(self, most: int) -> int:
        return max(2, min(len(self._rows()) + 1, most))

    def _rows(self) -> list[Item | str]:
        """The items, and between them their groups' names while nothing is filtered."""
        rows: list[Item | str] = []
        group = ""
        for item in self.shown:
            if item.group and item.group != group and not self.query:
                rows.append(item.group)
            group = item.group
            rows.append(item)
        return rows

    def draw(self, room: int, height: int, pick: Callable[[Item], None]) -> list[Row]:
        """The title, then as many rows as fit around the one chosen."""
        rows = self._rows()
        most = height - 1
        now = next((n for n, row in enumerate(rows) if self._is_chosen(row)), 0)
        if now < self.top + 1:
            self.top = max(0, now - 1)  # with the group's name over its first item
        if now >= self.top + most:
            self.top = now - most + 1
        self.top = max(0, min(self.top, len(rows) - most))
        many = f"{self.at + 1} of {len(self.shown)}" if len(rows) > most else ""
        title: list[Span] = [("class:strong", clean(self.title))]
        out = [Row(Line(sides(title, [("class:faint", many)], room - 4)), 2, room - 4)]
        if not rows:
            return [*out, Row(Line([("class:quiet", clip(self.empty, room - 4))]), 2, room - 4)]
        widest = max((width(clean(item.label)) for item in self.shown), default=0)
        for row in rows[self.top : self.top + most]:
            if isinstance(row, str):
                out.append(Row(Line([("class:faint", clip(clean(row), room - 4))]), 2, room - 4))
            else:
                out.append(self._draw_item(row, room, min(widest, room // 2), pick))
        return out

    def _is_chosen(self, row: Item | str) -> bool:
        return bool(self.shown) and row is self.shown[self.at]

    def _draw_item(self, item: Item, room: int, widest: int, pick: Callable[[Item], None]) -> Row:
        chosen = self._is_chosen(item)
        shade = "class:picked" if chosen else ""
        mark = item.mark or " "
        right = clean(item.right)
        free = room - 6 - (width(right) + 2 if right else 0)
        label = clip(clean(item.label), free)
        left: list[Span] = [
            (f"{shade} class:accent", f"{'›' if chosen else ' '} "),  # noqa: RUF001
            (f"{shade} class:accent", f"{mark} ") if any(i.mark for i in self.items) else ("", ""),
            (f"{shade} class:strong" if chosen else shade, label),
        ]
        spare = free - length(left)
        if item.detail and spare > 8:
            gap = max(2, widest - width(label) + 2)
            detail = clip(clean(item.detail), spare - gap) if spare - gap > 6 else ""
            left += [(shade, " " * gap), (f"{shade} class:quiet", detail)] if detail else []
        end: list[Span] = [(f"{shade} class:quiet", right)] if right else []
        spans = [(style or shade, text) for style, text in sides(left, end, room - 3) if text]
        return Row(Line(spans, fill=shade, action=lambda: pick(item)), 1, room - 2)


def columns(pairs: Sequence[tuple[str, str]], room: int) -> list[Line]:
    """Keys and what they do, in as many columns as fit."""
    keys = max(width(key) for key, _ in pairs)
    each = keys + 2 + max(width(said) for _, said in pairs) + 3
    across = max(1, (room + 3) // each)
    down = -(-len(pairs) // across)
    out = []
    for row in range(down):
        spans: list[Span] = []
        for col in range(across):
            index = col * down + row
            if index >= len(pairs):
                continue
            key, said = pairs[index]
            spans += [
                ("class:accent", f"{key:<{keys}}  "),
                ("class:quiet", clip(said, room - keys - 2)),
            ]
            spans.append(("", " " * max(0, each * (col + 1) - length(spans))))
        out.append(Line(spans))
    return out
