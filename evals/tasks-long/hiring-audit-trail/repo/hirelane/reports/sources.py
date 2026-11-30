"""Source of hire: for each candidate source, how many candidates, applications and hires.
Forgotten candidates still count (their source is kept); a candidate without a source
counts under "(none)"."""

from dataclasses import dataclass

from hirelane.reports.tables import percent, render_table


@dataclass(frozen=True)
class SourceRow:
    source: str
    candidates: int
    applications: int
    hires: int


def sources(hl) -> list[SourceRow]:
    by_source: dict[str, list[int]] = {}
    candidate_source = {}
    for row in hl.store.rows("candidates"):
        source = row["source"] or "(none)"
        candidate_source[row["id"]] = source
        by_source.setdefault(source, [0, 0, 0])[0] += 1
    for row in hl.store.rows("applications"):
        source = candidate_source.get(row["candidate_id"], "(none)")
        counts = by_source.setdefault(source, [0, 0, 0])
        counts[1] += 1
        if row["stage"] == "hired":
            counts[2] += 1
    return [
        SourceRow(source, *counts)
        for source, counts in sorted(by_source.items(), key=lambda item: (-item[1][2], item[0]))
    ]


def render_sources(rows: list[SourceRow]) -> str:
    return render_table(
        ["source", "candidates", "applications", "hires", "hire rate"],
        [
            [row.source, row.candidates, row.applications, row.hires, percent(row.hires, row.applications)]
            for row in rows
        ],
        right={1, 2, 3, 4},
    )
