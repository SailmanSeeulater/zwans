"""The conversation on the screen: what part of it shows, what's selected, and searching it.

Only the blocks that can be seen are ever laid out. The place is kept as a block and a line of
it, not a line number, so nothing has to be measured to know where it is: opening a session
with thousands of blocks, or changing the window's width, costs one screenful.
"""

from zwans.cli.tui import draw
from zwans.cli.tui.blocks import Block, Call, Conversation, End
from zwans.cli.tui.draw import Hands
from zwans.cli.tui.pane import Row
from zwans.cli.tui.text import Line, width

WIDEST = 104  # cells of a line of text: longer ones are hard to read


def column(room: int) -> tuple[int, int]:
    """Where text goes in a pane `room` cells wide: how far in, and how wide."""
    margin = 1 if room < 50 else 2 if room < 90 else 3
    wide = min(room - 2 * margin, WIDEST)
    return max(margin, (room - wide) // 2), max(wide, 1)


class View:
    def __init__(self, conversation: Conversation, hands: Hands) -> None:
        self.conversation = conversation
        self.hands = hands
        self.follow = True  # keep the newest in sight
        self.selected: Block | None = None
        self.query = ""
        self.matches: list[tuple[Block, list[Block]]] = []  # and the blocks each is inside
        self.match = 0
        self._ended = 0  # how many blocks there were when they did
        self._anchor: tuple[Block, int] | None = None  # the top row: a block, and a line of it
        self._flat: list[Block] = []
        self._index: dict[int, int] = {}
        self._shape = -1
        self._room = 80
        self._height = 24
        self._first = (0, 0)  # the top row as last drawn: a block's place, and a line of it
        self._last = 0  # the last block in sight

    # -- drawing

    def draw(self, room: int, height: int) -> list[Row]:
        inset, self._room = column(room)
        self._height = height
        blocks = self._blocks()
        if not blocks:
            return []
        rows = self._from_top(height) if not self.follow else None
        if rows is None:
            self.to_end()
            rows = self._from_bottom(height)
            self._ended = len(self.conversation.blocks)
        out = []
        for index, line in rows:
            block = blocks[index]
            mark = None
            if block is self.selected and (line.spans or line.fill):
                mark = ("class:accent", "▌")
            found = self._found(line, block) if self.query else ()
            out.append(Row(line, inset, self._room, mark=mark, found=found))
        if not self.follow and len(blocks) > 1:
            self._thumb(out, room, height)
        return out

    def _blocks(self) -> list[Block]:
        if self._shape != self.conversation.shape:
            self._flat = list(self.conversation.visible())
            self._index = {id(block): i for i, block in enumerate(self._flat)}
            self._shape = self.conversation.shape
        return self._flat

    def _lines(self, index: int) -> list[Line]:
        """A block's lines, with the blank ones between it and the block before."""
        block = self._flat[index]
        lines = draw.lines(block, self._room, self.hands)
        blank = draw.gap(self._flat[index - 1], block) if index else 1
        return [Line([])] * blank + lines if lines else []

    def _from_bottom(self, height: int) -> list[tuple[int, Line]]:
        rows: list[tuple[int, Line]] = []
        foot = 1 if height > 8 else 0  # a little air above what's docked below
        index = len(self._flat)
        while index and len(rows) < height - foot:
            index -= 1
            rows[:0] = [(index, line) for line in self._lines(index)]
        over = max(0, len(rows) - (height - foot))
        self._first = (index, over)
        self._last = len(self._flat) - 1
        return rows[over:]

    def _from_top(self, height: int) -> list[tuple[int, Line]] | None:
        """From where the person scrolled to, or None when the end is in sight from there."""
        index, offset = self._place()
        self._first = (index, offset)
        rows: list[tuple[int, Line]] = []
        at = index
        while at < len(self._flat) and len(rows) < height:
            lines = self._lines(at)
            rows += [(at, line) for line in (lines[offset:] if at == index else lines)]
            at += 1
        if len(rows) < height:
            return None
        self._last = at - 1
        return rows[:height]

    def _place(self) -> tuple[int, int]:
        """The anchor as a place in the blocks as they are now."""
        if self._anchor is None:
            return self._first
        block, offset = self._anchor
        index = self._index.get(id(block))
        if index is None:  # what it was inside has closed
            return min(self._first[0], len(self._flat) - 1), 0
        return index, min(offset, max(0, len(self._lines(index)) - 1))

    def _thumb(self, rows: list[Row], room: int, height: int) -> None:
        """How far through the conversation this is, at the edge, while it's scrolled back."""
        total = len(self._flat)
        size = max(1, round(height * (self._last - self._first[0] + 1) / total))
        size = min(size, height // 2)
        at = round((height - size) * self._first[0] / max(1, total - 1))
        for index in range(at, min(at + size, len(rows))):
            rows[index].end = ("class:faint", "▐")

    # -- moving

    def scroll(self, by: int) -> None:
        """Move by lines: down for more than 0."""
        if not self._blocks():
            return
        index, offset = self._place() if not self.follow else self._first
        if self.follow and by > 0:
            return
        offset += by
        while offset < 0 and index > 0:
            index -= 1
            offset += len(self._lines(index))
        offset = max(0, offset)
        while index < len(self._flat) and offset >= (size := len(self._lines(index))):
            offset -= size
            index += 1
        if index >= len(self._flat):
            self.to_end()
            return
        self.follow = False
        self._anchor = (self._flat[index], offset)

    def page(self, by: int) -> None:
        self.scroll(by * max(1, self._height - 2))

    def to_end(self) -> None:
        self.follow, self._anchor = True, None

    @property
    def unseen(self) -> int:
        """How many blocks have come since the person scrolled away."""
        return max(0, len(self.conversation.blocks) - self._ended)

    def to_start(self) -> None:
        if blocks := self._blocks():
            self.follow, self._anchor = False, (blocks[0], 0)

    def hold(self) -> None:
        """Keep the top row where it is, as when a block in sight opens."""
        if self.follow and self._blocks():
            index, offset = self._first
            if index < len(self._flat):
                self.follow, self._anchor = False, (self._flat[index], offset)

    def show(self, block: Block) -> None:
        """Bring a block into sight, moving no more than that takes."""
        self._blocks()
        index = self._index.get(id(block))
        if index is None:
            return
        first, offset = self._place() if not self.follow else self._first
        if (index, 1) <= (first, offset):  # above, or cut off at the top
            self.follow, self._anchor = False, (block, 0)
            return
        used = sum(len(self._lines(at)) for at in range(first, min(index + 1, first + 400)))
        if index - first < 400 and used - offset <= self._height:
            return
        size = len(self._lines(index))
        if size >= self._height - 1:
            self.follow, self._anchor = False, (block, 0)
            return
        at, room = index, self._height - 1 - size
        while at > 0 and room > 0:
            at -= 1
            room -= len(self._lines(at))
        self.follow, self._anchor = False, (self._flat[at], max(0, -room))

    # -- selecting

    def _selectable(self, index: int) -> bool:
        block = self._flat[index]
        return not isinstance(block, End) and (block.folds or bool(block.text.strip()))

    def select(self, by: int) -> None:
        """Select the next block (or the one before), scrolling through one that's longer
        than the screen first."""
        blocks = self._blocks()
        if not blocks:
            return
        now = self._index.get(id(self.selected)) if self.selected is not None else None
        if now is None:
            # Start at the last block in sight.
            index = next(
                (i for i in range(min(self._last, len(blocks) - 1), -1, -1) if self._selectable(i)),
                None,
            )
        else:
            if by > 0 and self._cut_below(now):
                self.scroll(max(1, self._height - 3))
                return
            if by < 0 and self._cut_above(now):
                self.scroll(-max(1, self._height - 3))
                return
            step = 1 if by > 0 else -1
            index = now + step
            while 0 <= index < len(blocks) and not self._selectable(index):
                index += step
            if not 0 <= index < len(blocks):
                if by > 0:
                    self.to_end()
                else:
                    self.to_start()
                return
        if index is not None:
            self.selected = blocks[index]
            self.show(self.selected)

    def _cut_above(self, index: int) -> bool:
        first, offset = self._first
        return first == index and offset > 1

    def _cut_below(self, index: int) -> bool:
        first, offset = self._first
        if self.follow or not first <= index <= self._last:
            return False
        used = sum(len(self._lines(at)) for at in range(first, index + 1)) - offset
        return used > self._height

    # -- searching

    def find(self, query: str) -> None:
        """Look for `query` in everything said and done, folded or not, and go to the last
        place it is: what was looked for is mostly recent."""
        self.query = query.strip().lower()
        self.matches = []
        if self.query:
            self._search(self.conversation.blocks, [])
        self.match = max(0, len(self.matches) - 1)
        if self.matches:
            self._go()

    def _search(self, blocks: list[Block], inside: list[Block]) -> None:
        for block in blocks:
            if self.query in block.searched().lower():
                self.matches.append((block, inside))
            if isinstance(block, Call) and block.inside:
                self._search(block.inside, [*inside, block])

    def next_match(self, by: int) -> None:
        if self.matches:
            self.match = (self.match + by) % len(self.matches)
            self._go()

    def _go(self) -> None:
        block, inside = self.matches[self.match]
        for outer in inside:
            if not outer.open:
                self.conversation.toggle(outer)
        self._blocks()
        if block.folds and not self._holds(block):
            while not (block.open and (block.full or not block.clipped)):
                self.conversation.toggle(block)
                if self._holds(block) or not block.open:
                    break
        self.selected = block
        self.show(block)
        self._show_line(block)

    def _holds(self, block: Block) -> bool:
        lines = draw.lines(block, self._room, self.hands)
        return any(self.query in line.text.lower() for line in lines)

    def _show_line(self, block: Block) -> None:
        """Scroll within a long block to the line that was looked for."""
        self._blocks()
        index = self._index.get(id(block))
        if index is None:
            return
        lines = self._lines(index)
        at = next((i for i, line in enumerate(lines) if self.query in line.text.lower()), 0)
        if at >= self._height - 2 and len(lines) >= self._height - 1:
            self.follow, self._anchor = False, (block, at - self._height // 2)

    def _found(self, line: Line, block: Block) -> list[tuple[int, int, str]]:
        text = line.text.lower()
        found = []
        now = self.matches and block is self.matches[self.match][0]
        style = "class:found class:found.now" if now else "class:found"
        at = text.find(self.query)
        while at >= 0:
            start = width(text[:at])
            found.append((start, start + width(self.query), style))
            at = text.find(self.query, at + len(self.query))
        return found
