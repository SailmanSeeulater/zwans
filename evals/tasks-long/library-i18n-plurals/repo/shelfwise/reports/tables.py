"""Plain-text tables for the reports.

Columns are separated by two spaces and padded to their widest cell, the heading row
included; numeric columns are right-aligned. Trailing spaces are dropped.
"""


def render_table(headers: list[str], rows: list[list], numeric: set[int] | None = None) -> list[str]:
    numeric = numeric or set()
    cells = [[str(h) for h in headers]] + [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    lines = []
    for row in cells:
        parts = [
            cell.rjust(widths[i]) if i in numeric else cell.ljust(widths[i])
            for i, cell in enumerate(row)
        ]
        lines.append("  ".join(parts).rstrip())
    return lines
