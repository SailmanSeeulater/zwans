"""Openings: every job with its openings, hires so far and applications per open stage."""

from dataclasses import dataclass

from hirelane import stages
from hirelane.reports.tables import render_table


@dataclass(frozen=True)
class OpeningRow:
    job_id: str
    title: str
    status: str
    openings: int
    hired: int
    by_stage: dict[str, int]


def openings(hl) -> list[OpeningRow]:
    result = []
    for job in hl.list_jobs():
        counts = hl.board_index.counts(job.id)
        result.append(
            OpeningRow(
                job.id,
                job.title,
                job.status,
                job.openings,
                counts["hired"],
                {stage: counts[stage] for stage in stages.OPEN_STAGES},
            )
        )
    return result


def render_openings(rows: list[OpeningRow]) -> str:
    return render_table(
        ["job", "title", "status", "openings", "hired", *stages.OPEN_STAGES],
        [
            [row.job_id, row.title, row.status, row.openings, row.hired]
            + [row.by_stage[stage] for stage in stages.OPEN_STAGES]
            for row in rows
        ],
        right={3, 4, 5, 6, 7, 8},
    )
