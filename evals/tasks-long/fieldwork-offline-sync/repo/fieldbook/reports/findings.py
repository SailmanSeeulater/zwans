"""Open findings by severity: one row per site with any open finding, worst sites first."""

from fieldbook import ids
from fieldbook.models import SEVERITIES
from fieldbook.reports.tables import render_rows

RANK = {severity: index for index, severity in enumerate(SEVERITIES)}


def open_findings_report(fb, region: str | None = None) -> list[dict]:
    store = fb.store
    sites = {row["id"]: row for row in store.rows("sites")}
    per_site: dict[str, dict] = {}
    for finding in store.rows("findings"):
        if finding["status"] != "open":
            continue
        site = sites.get(finding["site_id"])
        if site is None:
            continue
        if region is not None and site.get("region", "").lower() != region.lower():
            continue
        row = per_site.setdefault(
            site["id"],
            {"site": site["id"], "name": site["name"], **{s: 0 for s in SEVERITIES},
             "total": 0, "overdue": 0},
        )
        row[finding["severity"]] += 1
        row["total"] += 1
        if finding.get("due") and finding["due"] < fb.clock()[:10]:
            row["overdue"] += 1
    rows = list(per_site.values())
    rows.sort(key=lambda r: (*(-r[s] for s in reversed(SEVERITIES)), ids.sort_key(r["site"])))
    return rows


def totals(rows: list[dict]) -> dict:
    total = {s: 0 for s in SEVERITIES}
    for row in rows:
        for severity in SEVERITIES:
            total[severity] += row[severity]
    total["total"] = sum(total[s] for s in SEVERITIES)
    return total


def render(rows: list[dict]) -> str:
    columns = ["site", "name", *reversed(SEVERITIES), "total", "overdue"]
    return render_rows(rows, columns)
