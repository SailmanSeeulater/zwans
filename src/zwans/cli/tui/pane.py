"""Puts lines on the screen: a part of the layout that asks for its rows each time it's drawn,
and passes clicks and the wheel back to them.

prompt_toolkit's own Window walks every character of its content for each frame. A pane's
lines keep their cells once worked out, so drawing them again only copies them, which is what
keeps a long conversation quick to scroll.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from prompt_toolkit.key_binding import KeyBindingsBase
from prompt_toolkit.layout.containers import Container
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.mouse_handlers import MouseHandlers
from prompt_toolkit.layout.screen import Screen, WritePosition
from prompt_toolkit.mouse_events import MouseEvent, MouseEventType

from zwans.cli.tui.text import Line, char_of

if TYPE_CHECKING:
    from prompt_toolkit.key_binding.key_bindings import NotImplementedOrNone


@dataclass
class Row:
    """A line where it goes: how far in, and how wide. `mark` is drawn just before it."""

    line: Line
    x: int = 0
    width: int = 0  # 0 for the rest of the pane
    mark: tuple[str, str] | None = None  # a style and one character
    end: tuple[str, str] | None = None  # the same, in the pane's last column
    found: Sequence[tuple[int, int, str]] = ()  # cells to restyle: from, to, and the style


type Draw = Callable[[int, int], Sequence[Row]]  # the rows for a width and a height


class Pane(Container):
    def __init__(
        self,
        draw: Draw,
        height: Callable[[], int],
        width: Callable[[], int] | None = None,
        style: str = "",
        scroll: Callable[[int], None] | None = None,
    ) -> None:
        self._draw = draw
        self._height = height
        self._width = width
        self.style = style
        self._scroll = scroll
        self.rows: Sequence[Row] = ()  # as last drawn
        self.top = self.left = 0

    def reset(self) -> None:
        pass

    def preferred_width(self, max_available_width: int) -> Dimension:
        return Dimension.exact(self._width()) if self._width is not None else Dimension()

    def preferred_height(self, width: int, max_available_height: int) -> Dimension:
        return Dimension.exact(self._height())

    def get_children(self) -> list[Container]:
        return []

    def get_key_bindings(self) -> KeyBindingsBase | None:
        return None

    def write_to_screen(
        self,
        screen: Screen,
        mouse_handlers: MouseHandlers,
        write_position: WritePosition,
        parent_style: str,
        erase_bg: bool,
        z_index: int | None,
    ) -> None:
        width, height = write_position.width, write_position.height
        left, top = write_position.xpos, write_position.ypos
        self.left, self.top = left, top
        if width <= 0 or height <= 0:
            self.rows = ()
            return
        self.rows = self._draw(width, height)[:height]
        base = f"{parent_style} {self.style}".strip()
        blank = char_of(" ", base)
        empty = dict.fromkeys(range(left, left + width), blank)
        for index in range(height):
            cells = screen.data_buffer[top + index]
            row = self.rows[index] if index < len(self.rows) else None
            if row is None:
                cells.update(empty)
                continue
            room = min(row.width or width - row.x, width - row.x)
            if row.x or room < width:
                cells.update(empty)
            if room > 0:
                cells.update(row.line.draw(left + row.x, room, base))
            if row.mark is not None and row.x:
                cells[left + row.x - 1] = char_of(row.mark[1], f"{base} {row.mark[0]}")
            if row.end is not None:
                cells[left + width - 1] = char_of(row.end[1], f"{base} {row.end[0]}")
            for start, end, style in row.found:
                for column in range(left + row.x + start, min(left + row.x + end, left + width)):
                    cell = cells[column]
                    cells[column] = char_of(cell.char, f"{cell.style} {style}")
        screen.width = max(screen.width, left + width)
        screen.height = max(screen.height, top + height)
        mouse_handlers.set_mouse_handler_for_range(
            left, left + width, top, top + height, self._mouse
        )

    def _mouse(self, event: MouseEvent) -> "NotImplementedOrNone":
        """Clicks go to what was drawn under them; anything else is left for others."""
        if event.event_type == MouseEventType.SCROLL_UP and self._scroll is not None:
            self._scroll(-3)
            return None
        if event.event_type == MouseEventType.SCROLL_DOWN and self._scroll is not None:
            self._scroll(3)
            return None
        if event.event_type != MouseEventType.MOUSE_UP:
            return NotImplemented
        index = event.position.y - self.top
        if not 0 <= index < len(self.rows):
            return NotImplemented
        row = self.rows[index]
        column = event.position.x - self.left - row.x
        for hit in row.line.hits:
            if hit.start <= column < hit.end:
                hit.action()
                return None
        if row.line.action is not None:
            row.line.action()
            return None
        return NotImplemented
