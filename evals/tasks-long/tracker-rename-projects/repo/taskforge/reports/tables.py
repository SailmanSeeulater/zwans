"""Plain text tables for the reports: columns padded to their widest cell, numbers right."""


def table(headers: list[str], rows: list[list], footer: list | None = None) -> list[str]:
    cells = [[str(cell) for cell in row] for row in [headers, *rows, *([footer] if footer else [])]]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    numeric = [
        all(_is_number(row[i]) for row in cells[1:] if row[i]) and len(cells) > 1
        for i in range(len(headers))
    ]

    def line(row: list[str]) -> str:
        parts = [
            cell.rjust(width) if is_number else cell.ljust(width)
            for cell, width, is_number in zip(row, widths, numeric, strict=True)
        ]
        return "  ".join(parts).rstrip()

    lines = [line(cells[0])]
    lines += [line(row) for row in cells[1 : len(rows) + 1]]
    if footer:
        lines.append("-" * len(lines[0]))
        lines.append(line(cells[-1]))
    return lines


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def bar(value: int, scale: int = 1) -> str:
    return "#" * max(0, value // max(scale, 1))
