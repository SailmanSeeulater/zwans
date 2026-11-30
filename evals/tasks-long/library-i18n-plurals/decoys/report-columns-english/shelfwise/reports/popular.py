"""The most borrowed titles over a period (checkouts made in it, both ends included),
most checkouts first, then by title id."""

from collections import Counter
from dataclasses import dataclass
from datetime import date

from shelfwise import ids
from shelfwise.i18n import Translator

EN = Translator("en")
from shelfwise.reports.tables import render_table


@dataclass(frozen=True)
class PopularLine:
    rank: int
    title_id: str
    title: str
    author: str
    checkouts: int


@dataclass(frozen=True)
class PopularReport:
    start: date
    end: date
    lines: list[PopularLine]


def popular(library, start: date, end: date, limit: int = 10) -> PopularReport:
    store = library.store
    counts: Counter[str] = Counter()
    for loan in store.rows("loans"):
        if start <= date.fromisoformat(loan["out_on"]) <= end:
            copy = store.get("copies", loan["copy_id"])
            counts[copy["title_id"]] += 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], ids.sort_key(item[0])))
    lines = []
    for rank, (title_id, checkouts) in enumerate(ranked[:limit], start=1):
        title = store.get("titles", title_id)
        lines.append(PopularLine(rank, title_id, title["title"], title["author"], checkouts))
    return PopularReport(start, end, lines)


def render_popular(report: PopularReport, language: str = "en") -> str:
    t = Translator(language)
    out = [t("report.popular.title", start=report.start, end=report.end), ""]
    if not report.lines:
        out.append(t("report.popular.empty"))
        return "\n".join(out) + "\n"
    rows = [[line.rank, line.title, line.author, line.checkouts] for line in report.lines]
    headers = [
        EN("report.col.rank"),
        EN("report.col.title"),
        EN("report.col.author"),
        EN("report.col.checkouts"),
    ]
    out.extend(render_table(headers, rows, {0, 3}))
    return "\n".join(out) + "\n"
