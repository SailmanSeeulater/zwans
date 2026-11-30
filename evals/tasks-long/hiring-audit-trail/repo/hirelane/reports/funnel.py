"""The pipeline funnel: how many applications reached each stage, and how many of those
went on to the next one. An application "reached" a stage if the stage is anywhere in its
history, so moving back doesn't undo having reached it."""

from dataclasses import dataclass

from hirelane import stages
from hirelane.reports.tables import percent, render_table

FUNNEL = ("applied", "screen", "interview", "offer", "hired")


@dataclass(frozen=True)
class FunnelRow:
    stage: str
    reached: int
    went_on: int

    @property
    def conversion(self) -> str:
        return percent(self.went_on, self.reached)


@dataclass(frozen=True)
class Funnel:
    job_id: str | None
    rows: list[FunnelRow]
    rejected: int
    withdrawn: int

    def to_dict(self) -> dict:
        return {
            "job": self.job_id,
            "stages": {row.stage: {"reached": row.reached, "went_on": row.went_on} for row in self.rows},
            "rejected": self.rejected,
            "withdrawn": self.withdrawn,
        }


def funnel(hl, job_id: str | None = None) -> Funnel:
    if job_id is not None:
        hl.job(job_id)
    rows = hl.store.rows("applications")
    if job_id is not None:
        rows = [row for row in rows if row["job_id"] == job_id]
    reached = {stage: 0 for stage in FUNNEL}
    went_on = {stage: 0 for stage in FUNNEL}
    for row in rows:
        seen = {change["stage"] for change in row["history"]}
        for position, stage in enumerate(FUNNEL):
            if stage not in seen:
                continue
            reached[stage] += 1
            if any(later in seen for later in FUNNEL[position + 1 :]):
                went_on[stage] += 1
    result = [FunnelRow(stage, reached[stage], went_on[stage]) for stage in FUNNEL]
    rejected = sum(1 for row in rows if row["stage"] == "rejected")
    withdrawn = sum(1 for row in rows if row["stage"] == "withdrawn")
    return Funnel(job_id, result, rejected, withdrawn)


def render_funnel(report: Funnel) -> str:
    table = render_table(
        ["stage", "reached", "went on", "rate"],
        [
            [row.stage, row.reached, row.went_on, row.conversion if row.stage != "hired" else ""]
            for row in report.rows
        ],
        right={1, 2, 3},
    )
    return table + f"rejected {report.rejected}, withdrawn {report.withdrawn}\n"


assert set(FUNNEL) <= set(stages.STAGES)
