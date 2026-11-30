"""The daily run (`shelfwise daily`, usually from cron early in the morning).

1. Due-soon notices: every open loan due between today and `due_soon_days` from now that
   hasn't had one gets into one notice per member, items listed by due date, then barcode.
2. Overdue notices: every open loan past its due date that hasn't had one gets its own
   notice, in loan order.
3. Holds left on the hold shelf past their last day expire, and their copies move on.

Running it twice on the same day writes nothing new the second time.
"""

from collections import defaultdict
from dataclasses import dataclass, replace

from shelfwise import ids
from shelfwise.models import Hold, Loan, Notice


@dataclass(frozen=True)
class DailyRun:
    due_soon: list[Notice]
    overdue: list[Notice]
    expired: list[Hold]


def _due_soon(library, today) -> list[Notice]:
    horizon = library.ctx.policy.due_soon_days
    grouped: dict[str, list[Loan]] = defaultdict(list)
    for loan in library.loans.open_loans():
        if loan.due_soon_sent:
            continue
        if 0 <= (loan.due_on - today).days <= horizon:
            grouped[loan.member_id].append(loan)
    notices = []
    for member_id in sorted(grouped, key=ids.sort_key):
        member = library.members.get(member_id)
        items = []
        for loan in grouped[member_id]:
            copy = library.catalogue.copy(loan.copy_id)
            title = library.catalogue.title(copy.title_id)
            items.append({"title": title.title, "barcode": copy.barcode, "due": loan.due_on})
            library.loans.save(replace(loan, due_soon_sent=True))
        items.sort(key=lambda item: (item["due"], item["barcode"]))
        notices.append(library.notices.queue(member, "due_soon", items=items, count=len(items)))
    return notices


def _overdue(library, today) -> list[Notice]:
    notices = []
    for loan in library.loans.open_loans():
        if loan.overdue_sent or loan.due_on >= today:
            continue
        member = library.members.get(loan.member_id)
        copy = library.catalogue.copy(loan.copy_id)
        title = library.catalogue.title(copy.title_id)
        notices.append(
            library.notices.queue(
                member,
                "overdue",
                title=title.title,
                barcode=copy.barcode,
                due=loan.due_on,
                count=loan.days_overdue(today),
            )
        )
        library.loans.save(replace(loan, overdue_sent=True))
    return notices


def run_daily(library) -> DailyRun:
    today = library.today()
    with library.operation("daily"):
        due_soon = _due_soon(library, today)
        overdue = _overdue(library, today)
        expired = library.holds.expire()
    return DailyRun(due_soon, overdue, expired)
