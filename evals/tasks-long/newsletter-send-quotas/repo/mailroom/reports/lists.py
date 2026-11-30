"""The list growth report: per calendar month, who joined and who left a list.

    {"list": "l1", "months": [{"month": "2026-02", "joined": 12, "left": 1,
                                "total": 40}, ...]}

"joined" counts subscribers by the month they were added, "left" those who unsubscribed
or bounced that month (by unsubscribed_at; bounces without a time count in the month
they joined), and "total" is the number of pending or active subscribers at the end of
the month.
"""

from mailroom import clock as clocks
from mailroom.reports.tables import number, table


def list_growth(room, list_id: str) -> dict:
    room.lists.get(list_id)
    rows = room.store.find("subscribers", list_id=list_id)
    joined: dict[str, int] = {}
    left: dict[str, int] = {}
    for row in rows:
        month = clocks.month_of(row["created_at"]) if row["created_at"] else "unknown"
        joined[month] = joined.get(month, 0) + 1
        if row["status"] in ("unsubscribed", "bounced"):
            when = row.get("unsubscribed_at") or row["created_at"]
            left_month = clocks.month_of(when) if when else "unknown"
            left[left_month] = left.get(left_month, 0) + 1
    months = []
    total = 0
    for month in sorted(set(joined) | set(left)):
        total += joined.get(month, 0) - left.get(month, 0)
        months.append(
            {
                "month": month,
                "joined": joined.get(month, 0),
                "left": left.get(month, 0),
                "total": total,
            }
        )
    return {"list": list_id, "months": months}


def render_list_growth(report: dict) -> list[str]:
    rows = [
        [m["month"], number(m["joined"]), number(m["left"]), number(m["total"])]
        for m in report["months"]
    ]
    return [f"list {report['list']}", *table(["month", "joined", "left", "total"], rows)]
