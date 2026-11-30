"""Plain-text tables for the reports."""


def table(headers: list[str], rows: list[list], right: frozenset[int] = frozenset()) -> str:
    cells = [[str(cell) for cell in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in cells:
        for position, cell in enumerate(row):
            widths[position] = max(widths[position], len(cell))

    def line(row: list[str]) -> str:
        parts = []
        for position, cell in enumerate(row):
            if position in right:
                parts.append(cell.rjust(widths[position]))
            else:
                parts.append(cell.ljust(widths[position]))
        return "  ".join(parts).rstrip()

    out = [line(headers), line(["-" * width for width in widths])]
    out += [line(row) for row in cells]
    return "\n".join(out)


def percent(part: int, whole: int) -> str:
    if whole == 0:
        return "-"
    return f"{100 * part / whole:.0f}%"


def hours(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}"
