"""Circulation per branch over a period: checkouts made there, items returned there and
holds placed for pickup there, both ends of the period included."""

from dataclasses import dataclass
from datetime import date

from shelfwise import ids
from shelfwise.i18n import Translator

EN = Translator("en")
from shelfwise.reports.tables import render_table


@dataclass(frozen=True)
class BranchLine:
    branch_id: str
    code: str
    name: str
    checkouts: int
    returns: int
    holds: int


@dataclass(frozen=True)
class CirculationReport:
    start: date
    end: date
    lines: list[BranchLine]

    @property
    def totals(self) -> tuple[int, int, int]:
        return (
            sum(line.checkouts for line in self.lines),
            sum(line.returns for line in self.lines),
            sum(line.holds for line in self.lines),
        )


def _within(text: str | None, start: date, end: date) -> bool:
    return text is not None and start <= date.fromisoformat(text) <= end


def circulation(library, start: date, end: date) -> CirculationReport:
    store = library.store
    lines = []
    for branch in store.rows("branches"):
        checkouts = sum(
            1
            for loan in store.find("loans", branch_id=branch["id"])
            if _within(loan["out_on"], start, end)
        )
        returns = sum(
            1
            for loan in store.find("loans", returned_to=branch["id"])
            if _within(loan.get("returned_on"), start, end)
        )
        holds = sum(
            1
            for hold in store.find("holds", pickup_branch=branch["id"])
            if _within(hold["placed_on"], start, end)
        )
        lines.append(
            BranchLine(branch["id"], branch["code"], branch["name"], checkouts, returns, holds)
        )
    lines.sort(key=lambda line: ids.sort_key(line.branch_id))
    return CirculationReport(start, end, lines)


def render_circulation(report: CirculationReport, language: str = "en") -> str:
    t = Translator(language)
    out = [t("report.circulation.title", start=report.start, end=report.end), ""]
    if not report.lines:
        out.append(t("report.circulation.empty"))
        return "\n".join(out) + "\n"
    rows = [[line.name, line.checkouts, line.returns, line.holds] for line in report.lines]
    rows.append([t("report.total"), *report.totals])
    headers = [
        EN("report.col.branch"),
        EN("report.col.checkouts"),
        EN("report.col.returns"),
        EN("report.col.holds"),
    ]
    out.extend(render_table(headers, rows, {1, 2, 3}))
    return "\n".join(out) + "\n"
