"""Parts used: totals per part and per technician."""

from collections import Counter

from fixit.reports.tables import table


def parts_report(fx) -> dict:
    by_part: Counter[str] = Counter()
    by_technician: Counter[str] = Counter()
    for row in fx.store.rows("parts"):
        by_part[row["part"]] += row["quantity"]
        by_technician[row["technician_id"]] += row["quantity"]
    return {
        "by_part": dict(sorted(by_part.items())),
        "by_technician": dict(sorted(by_technician.items())),
    }


def render(report: dict) -> str:
    text = table(
        ["part", "used"], [[name, count] for name, count in report["by_part"].items()], {1}
    )
    return text + "\n\n" + table(
        ["technician", "used"],
        [[name, count] for name, count in report["by_technician"].items()],
        frozenset({1}),
    )
