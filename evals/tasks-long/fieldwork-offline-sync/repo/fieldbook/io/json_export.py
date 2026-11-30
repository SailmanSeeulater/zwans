"""Everything about one site as a JSON document: the site, its assets, its inspections with
their answers and findings, and the findings' photos."""

import json
from pathlib import Path

from fieldbook import ids
from fieldbook.errors import NotFound

SITE_KEYS = ("id", "name", "address", "region", "tags", "notes", "open_findings",
             "last_inspected")


def site_document(fb, site_id: str) -> dict:
    store = fb.store
    site = store.get("sites", site_id)
    if site is None:
        raise NotFound("site", site_id)
    inspections = []
    for row in store.find("inspections", site_id=site_id):
        findings = []
        for finding in store.find("findings", inspection_id=row["id"]):
            photos = [
                {key: photo[key] for key in ("id", "filename", "caption", "size_bytes")}
                for photo in store.find("photos", finding_id=finding["id"])
            ]
            findings.append({
                "id": finding["id"], "title": finding["title"],
                "severity": finding["severity"], "status": finding["status"],
                "due": finding.get("due"), "closed_on": finding.get("closed_on"),
                "tags": finding.get("tags", []), "photos": photos,
            })
        inspections.append({
            "id": row["id"], "template": row["template_id"], "asset": row.get("asset_id"),
            "inspector": row.get("inspector_id"), "scheduled": row.get("scheduled"),
            "status": row["status"], "completed_on": row.get("completed_on"),
            "answers": dict(sorted(row.get("answers", {}).items())),
            "score": row.get("score"), "findings": findings,
        })
    assets = [
        {key: asset.get(key) for key in ("id", "name", "kind", "serial", "tags")}
        for asset in store.find("assets", site_id=site_id)
    ]
    return {
        "site": {key: site.get(key) for key in SITE_KEYS},
        "assets": assets,
        "inspections": sorted(inspections, key=lambda item: ids.sort_key(item["id"])),
    }


def export_site(fb, site_id: str, path: Path | None = None) -> str:
    text = json.dumps(site_document(fb, site_id), indent=2, ensure_ascii=False) + "\n"
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text
