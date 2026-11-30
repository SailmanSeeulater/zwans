"""Items overdue on a given day: every open loan due before it, oldest due date first
(then by barcode), with how many days late each one is."""

from dataclasses import dataclass
from datetime import date

from shelfwise.reports.tables import render_table


@dataclass(frozen=True)
class OverdueLine:
    loan_id: str
    member_id: str
    member: str
    card: str
    barcode: str
    title: str
    due_on: date
    days: int


@dataclass(frozen=True)
class OverdueReport:
    on: date
    lines: list[OverdueLine]

    @property
    def members(self) -> int:
        return len({line.member_id for line in self.lines})


def overdue(library, on: date) -> OverdueReport:
    store = library.store
    lines = []
    for loan in store.rows("loans"):
        if loan["returned_on"]:
            continue
        due = date.fromisoformat(loan["due_on"])
        if due >= on:
            continue
        member = store.get("members", loan["member_id"])
        copy = store.get("copies", loan["copy_id"])
        title = store.get("titles", copy["title_id"])
        lines.append(
            OverdueLine(
                loan_id=loan["id"],
                member_id=member["id"],
                member=member["name"],
                card=member["card"],
                barcode=copy["barcode"],
                title=title["title"],
                due_on=due,
                days=(on - due).days,
            )
        )
    lines.sort(key=lambda line: (line.due_on, line.barcode))
    return OverdueReport(on, lines)


def render_overdue(report: OverdueReport) -> str:
    out = [f"Overdue on {report.on}", ""]
    if not report.lines:
        out.append("Nothing is overdue.")
        return "\n".join(out) + "\n"
    rows = [
        [line.member, line.card, line.barcode, line.title, line.due_on, f"{line.days} days"]
        for line in report.lines
    ]
    out.extend(render_table(["Member", "Card", "Barcode", "Title", "Due", "Late"], rows, {5}))
    out.append("")
    out.append(f"{len(report.lines)} loans are overdue.")
    out.append(f"{report.members} members have overdue items.")
    return "\n".join(out) + "\n"
