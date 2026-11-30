"""CSV exports of sites, assets and findings. The sites and assets files import back."""

import csv
import io

from fieldbook.text import join_cell

SITE_COLUMNS = ("id", "name", "address", "region", "tags", "notes", "open_findings",
                "last_inspected")
ASSET_COLUMNS = ("id", "site", "name", "kind", "serial", "tags")
FINDING_COLUMNS = ("id", "site", "site_name", "inspection", "asset", "title", "severity",
                   "status", "due", "closed_on", "tags")


def _write(columns, rows) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if row.get(c) is None else row.get(c) for c in columns])
    return out.getvalue()


def sites_csv(fb) -> str:
    rows = []
    for site in fb.sites():
        rows.append({
            "id": site.id, "name": site.name, "address": site.address, "region": site.region,
            "tags": join_cell(site.tags), "notes": site.notes,
            "open_findings": site.open_findings, "last_inspected": site.last_inspected,
        })
    return _write(SITE_COLUMNS, rows)


def assets_csv(fb, site_id: str | None = None) -> str:
    rows = [
        {"id": a.id, "site": a.site_id, "name": a.name, "kind": a.kind, "serial": a.serial,
         "tags": join_cell(a.tags)}
        for a in fb.assets(site_id=site_id)
    ]
    return _write(ASSET_COLUMNS, rows)


def findings_csv(fb, status: str | None = None) -> str:
    names = {row["id"]: row["name"] for row in fb.store.rows("sites")}
    rows = []
    for finding in fb.findings(status=status):
        rows.append({
            "id": finding.id, "site": finding.site_id,
            "site_name": names.get(finding.site_id, ""),
            "inspection": finding.inspection_id, "asset": finding.asset_id,
            "title": finding.title, "severity": finding.severity, "status": finding.status,
            "due": finding.due, "closed_on": finding.closed_on,
            "tags": join_cell(finding.tags),
        })
    return _write(FINDING_COLUMNS, rows)
