"""Inspections per site: how many are planned and done, when the site was last inspected,
the average score of its done inspections and how many findings are open."""

from fieldbook.reports.tables import render_rows


def _average(scores: list[int]) -> int | None:
    if not scores:
        return None
    return (2 * sum(scores) + len(scores)) // (2 * len(scores))


def site_summary(fb, region: str | None = None) -> list[dict]:
    rows = []
    inspections = fb.store.rows("inspections")
    for site in fb.sites(region=region):
        mine = [row for row in inspections if row["site_id"] == site.id]
        done = [row for row in mine if row["status"] == "done"]
        scores = [row["score"] for row in done if row.get("score") is not None]
        average = _average(scores)
        rows.append({
            "site": site.id,
            "name": site.name,
            "region": site.region,
            "planned": sum(1 for row in mine if row["status"] == "planned"),
            "done": len(done),
            "last_inspected": site.last_inspected,
            "average_score": average,
            "passed": None if average is None else average >= fb.settings.pass_mark,
            "open_findings": site.open_findings,
        })
    return rows


def render(rows: list[dict]) -> str:
    columns = ["site", "name", "region", "planned", "done", "last_inspected",
               "average_score", "open_findings"]
    return render_rows(rows, columns)
