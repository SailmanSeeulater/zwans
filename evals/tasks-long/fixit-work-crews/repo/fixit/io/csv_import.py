"""Importing work orders from CSV.

A row with an `id` that names an order updates that order; any other row creates one and
must have a `unit` and a `title`. In an update, an empty cell leaves the field as it is.
A technician can be given by id or by name. The whole file is one operation: the first
bad row stops the import with an ImportProblem naming its line (the header is line 1),
and nothing from the file is kept.
"""

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from fixit.errors import FixitError, ImportProblem
from fixit.io.columns import map_header


@dataclass
class ImportResult:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)


def read_rows(text: str) -> tuple[dict[str, int], list[tuple[int, list[str]]]]:
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise ImportProblem(1, "the file is empty") from None
    columns = map_header(header)
    rows = []
    for number, cells in enumerate(reader, start=2):
        if any(cell.strip() for cell in cells):
            rows.append((number, cells))
    return columns, rows


def _cell(cells: list[str], columns: dict[str, int], name: str) -> str:
    position = columns.get(name)
    if position is None or position >= len(cells):
        return ""
    return cells[position].strip()


def import_orders(fx, source: str | Path) -> ImportResult:
    text = Path(source).read_text(encoding="utf-8-sig") if isinstance(source, Path) else source
    columns, rows = read_rows(text)
    result = ImportResult()
    with fx.operation("import orders"):
        for line, cells in rows:
            try:
                _import_row(fx, columns, cells, result)
            except ImportProblem:
                raise
            except FixitError as exc:
                raise ImportProblem(line, str(exc)) from None
    return result


def _technician(fx, value: str) -> str | None:
    return fx.technicians.find(value).id if value else None


def _import_row(fx, columns: dict[str, int], cells: list[str], result: ImportResult) -> None:
    def cell(name: str) -> str:
        return _cell(cells, columns, name)

    order_id = cell("id")
    if order_id and fx.store.has("orders", order_id):
        changes = {
            name: cell(name)
            for name in ("title", "description", "category", "priority")
            if cell(name)
        }
        fx.orders.update(order_id, **changes)
        assignee = _technician(fx, cell("assignee"))
        if assignee:
            fx.orders.assign(order_id, assignee)
        result.updated.append(order_id)
        return
    if not cell("unit"):
        raise FixitError("a new order needs a unit")
    order = fx.orders.create(
        cell("unit"),
        cell("title"),
        category=cell("category") or "general",
        priority=cell("priority") or "normal",
        description=cell("description"),
        resident_id=cell("resident") or None,
        assignee=_technician(fx, cell("assignee")),
    )
    result.created.append(order.id)
