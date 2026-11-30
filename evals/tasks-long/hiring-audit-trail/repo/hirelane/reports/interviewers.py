"""Interviewers: interviews done and scheduled, scorecards filed and the average rating."""

from dataclasses import dataclass

from hirelane.reports.tables import render_table


@dataclass(frozen=True)
class InterviewerRow:
    interviewer: str
    done: int
    scheduled: int
    scorecards: int
    average_rating: float | None


def interviewers(hl) -> list[InterviewerRow]:
    table: dict[str, dict] = {}

    def entry(name: str) -> dict:
        return table.setdefault(name, {"done": 0, "scheduled": 0, "ratings": []})

    for row in hl.store.rows("interviews"):
        if row["status"] in ("done", "scheduled"):
            entry(row["interviewer"])[row["status"]] += 1
    for row in hl.store.rows("scorecards"):
        entry(row["interviewer"])["ratings"].append(row["rating"])
    return [
        InterviewerRow(
            name,
            counts["done"],
            counts["scheduled"],
            len(counts["ratings"]),
            sum(counts["ratings"]) / len(counts["ratings"]) if counts["ratings"] else None,
        )
        for name, counts in sorted(table.items())
    ]


def render_interviewers(rows: list[InterviewerRow]) -> str:
    return render_table(
        ["interviewer", "done", "scheduled", "scorecards", "avg rating"],
        [
            [
                row.interviewer,
                row.done,
                row.scheduled,
                row.scorecards,
                "-" if row.average_rating is None else f"{row.average_rating:.2f}",
            ]
            for row in rows
        ],
        right={1, 2, 3, 4},
    )
