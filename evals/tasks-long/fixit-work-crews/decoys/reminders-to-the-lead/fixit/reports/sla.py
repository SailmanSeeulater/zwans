"""The SLA report: how many done orders met their deadline.

Counts the orders done in the period (by the date they were closed, both ends included),
per priority and per technician (every member of the order's crew when it was done),
each with `closed`, `met` and `breached`. `overdue_now` counts the open orders
past their deadline at the time of the report.
"""

from dataclasses import dataclass, field
from datetime import date

from fixit.models import PRIORITIES, WorkOrder
from fixit.reports.tables import percent, table
from fixit.services import sla


@dataclass
class Tally:
    closed: int = 0
    met: int = 0

    @property
    def breached(self) -> int:
        return self.closed - self.met

    def to_dict(self) -> dict:
        return {"closed": self.closed, "met": self.met, "breached": self.breached}


@dataclass
class SlaReport:
    by_priority: dict[str, Tally] = field(default_factory=dict)
    by_technician: dict[str, Tally] = field(default_factory=dict)
    total: Tally = field(default_factory=Tally)
    overdue_now: int = 0


def sla_report(fx, start: date | None = None, end: date | None = None) -> SlaReport:
    now = fx.clock()
    report = SlaReport(by_priority={priority: Tally() for priority in PRIORITIES})
    for row in fx.store.rows("orders"):
        order = WorkOrder.from_row(row)
        if sla.is_overdue(order, now):
            report.overdue_now += 1
        result = sla.met(order)
        if result is None:
            continue
        closed = date.fromisoformat(order.closed_at[:10])
        if (start and closed < start) or (end and closed > end):
            continue
        tallies = [report.total, report.by_priority[order.priority]]
        for technician_id in order.assignees:
            tallies.append(report.by_technician.setdefault(technician_id, Tally()))
        for tally in tallies:
            tally.closed += 1
            tally.met += int(result)
    report.by_technician = dict(sorted(report.by_technician.items()))
    return report


def to_dict(report: SlaReport) -> dict:
    return {
        "by_priority": {key: tally.to_dict() for key, tally in report.by_priority.items()},
        "by_technician": {key: tally.to_dict() for key, tally in report.by_technician.items()},
        "total": report.total.to_dict(),
        "overdue_now": report.overdue_now,
    }


def render(report: SlaReport) -> str:
    rows = [
        [priority, tally.closed, tally.met, tally.breached, percent(tally.met, tally.closed)]
        for priority, tally in report.by_priority.items()
    ]
    total = report.total
    rows.append(["all", total.closed, total.met, total.breached, percent(total.met, total.closed)])
    text = table(["priority", "closed", "met", "breached", "met %"], rows, frozenset({1, 2, 3, 4}))
    if report.by_technician:
        text += "\n\n" + table(
            ["technician", "closed", "met", "met %"],
            [
                [key, tally.closed, tally.met, percent(tally.met, tally.closed)]
                for key, tally in report.by_technician.items()
            ],
            frozenset({1, 2, 3}),
        )
    return text + f"\n\nOverdue now: {report.overdue_now}"
