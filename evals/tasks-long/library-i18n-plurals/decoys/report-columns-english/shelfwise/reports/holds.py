"""The holds queue: titles people are waiting for, longest queue first (then by title id),
with how many copies could serve them."""

from collections import Counter
from dataclasses import dataclass

from shelfwise import ids
from shelfwise.i18n import Translator

EN = Translator("en")
from shelfwise.reports.tables import render_table


@dataclass(frozen=True)
class QueueLine:
    title_id: str
    title: str
    waiting: int
    copies: int


@dataclass(frozen=True)
class HoldsReport:
    lines: list[QueueLine]


def holds_queue(library) -> HoldsReport:
    store = library.store
    waiting: Counter[str] = Counter(
        hold["title_id"] for hold in store.rows("holds") if hold["status"] == "waiting"
    )
    lines = []
    for title_id, count in sorted(waiting.items(), key=lambda i: (-i[1], ids.sort_key(i[0]))):
        title = store.get("titles", title_id)
        copies = sum(
            1
            for copy in store.find("copies", title_id=title_id)
            if copy["status"] not in ("lost", "withdrawn")
        )
        lines.append(QueueLine(title_id, title["title"], count, copies))
    return HoldsReport(lines)


def render_holds(report: HoldsReport, language: str = "en") -> str:
    t = Translator(language)
    out = [t("report.holds.title"), ""]
    if not report.lines:
        out.append(t("report.holds.empty"))
        return "\n".join(out) + "\n"
    rows = [[line.title, line.waiting, line.copies] for line in report.lines]
    headers = [EN("report.col.title"), EN("report.col.waiting"), EN("report.col.copies")]
    out.extend(render_table(headers, rows, {1, 2}))
    return "\n".join(out) + "\n"
