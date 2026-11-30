"""Plain-text tables for the reports."""


def render_table(headers: list[str], rows: list[list], right: set[int] | None = None) -> str:
    right = right or set()
    cells = [[str(value) for value in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in cells:
        for column, value in enumerate(row):
            widths[column] = max(widths[column], len(value))

    def line(values: list[str]) -> str:
        parts = []
        for column, value in enumerate(values):
            if column in right:
                parts.append(value.rjust(widths[column]))
            else:
                parts.append(value.ljust(widths[column]))
        return "  ".join(parts).rstrip()

    out = [line(headers), line(["-" * width for width in widths])]
    out += [line(row) for row in cells]
    return "\n".join(out) + "\n"


def percent(part: int, whole: int) -> str:
    if whole == 0:
        return "-"
    return f"{100 * part / whole:.0f}%"


def days(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"
