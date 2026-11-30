"""Plain-text tables for the reports and the CLI."""


def render_table(columns: list[str], rows: list[list]) -> str:
    cells = [[("" if value is None else str(value)) for value in row] for row in rows]
    widths = [len(column) for column in columns]
    for row in cells:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(value))
    lines = ["  ".join(c.ljust(w) for c, w in zip(columns, widths, strict=True)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    for row in cells:
        lines.append("  ".join(v.ljust(w) for v, w in zip(row, widths, strict=True)).rstrip())
    return "\n".join(lines) + "\n"


def render_rows(rows: list[dict], columns: list[str]) -> str:
    return render_table(columns, [[row.get(column) for column in columns] for row in rows])
