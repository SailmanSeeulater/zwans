"""Per region: sites, assets, inspections done, open findings and the worst open severity."""

from fieldbook.models import SEVERITIES
from fieldbook.reports.tables import render_rows

RANK = {severity: index for index, severity in enumerate(SEVERITIES)}


def region_report(fb) -> list[dict]:
    store = fb.store
    regions: dict[str, dict] = {}
    site_region = {}
    for site in store.rows("sites"):
        name = site.get("region") or "(none)"
        site_region[site["id"]] = name
        entry = regions.setdefault(name, {"region": name, "sites": 0, "assets": 0, "done": 0,
                                          "open_findings": 0, "worst": None})
        entry["sites"] += 1
    for asset in store.rows("assets"):
        if asset["site_id"] in site_region:
            regions[site_region[asset["site_id"]]]["assets"] += 1
    for inspection in store.rows("inspections"):
        if inspection["status"] == "done" and inspection["site_id"] in site_region:
            regions[site_region[inspection["site_id"]]]["done"] += 1
    for finding in store.rows("findings"):
        if finding["status"] != "open" or finding["site_id"] not in site_region:
            continue
        entry = regions[site_region[finding["site_id"]]]
        entry["open_findings"] += 1
        if entry["worst"] is None or RANK[finding["severity"]] > RANK[entry["worst"]]:
            entry["worst"] = finding["severity"]
    return sorted(regions.values(), key=lambda entry: entry["region"])


def render(rows: list[dict]) -> str:
    return render_rows(rows, ["region", "sites", "assets", "done", "open_findings", "worst"])
