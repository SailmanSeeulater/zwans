"""Average days spent in each open stage, from the applications' stage histories. Time in
the current stage counts up to now for open applications."""

from dataclasses import dataclass

from hirelane import stages
from hirelane.clock import days_between
from hirelane.reports.tables import days, render_table


@dataclass(frozen=True)
class StageTime:
    stage: str
    applications: int
    average_days: float | None


def time_in_stage(hl, job_id: str | None = None) -> list[StageTime]:
    now = hl.clock()
    spans: dict[str, list[float]] = {stage: [] for stage in stages.OPEN_STAGES}
    for row in hl.store.rows("applications"):
        if job_id is not None and row["job_id"] != job_id:
            continue
        history = row["history"]
        for position, change in enumerate(history):
            if change["stage"] not in spans:
                continue
            if position + 1 < len(history):
                end = history[position + 1]["at"]
            elif stages.is_open(row["stage"]):
                end = now
            else:
                continue
            spans[change["stage"]].append(days_between(change["at"], end))
    return [
        StageTime(stage, len(values), sum(values) / len(values) if values else None)
        for stage, values in spans.items()
    ]


def render_time_in_stage(rows: list[StageTime]) -> str:
    return render_table(
        ["stage", "applications", "avg days"],
        [[row.stage, row.applications, days(row.average_days)] for row in rows],
        right={1, 2},
    )
