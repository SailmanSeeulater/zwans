"""Checking that every reference points at a record that exists (`fieldbook check`)."""

from fieldbook.services.scoring import inspection_score, site_figures

REFERENCES = (
    ("assets", "site_id", "sites"),
    ("inspections", "site_id", "sites"),
    ("inspections", "asset_id", "assets"),
    ("inspections", "template_id", "templates"),
    ("inspections", "inspector_id", "inspectors"),
    ("findings", "inspection_id", "inspections"),
    ("findings", "site_id", "sites"),
    ("photos", "finding_id", "findings"),
)


def reference_problems(store) -> list[str]:
    problems = []
    for table, column, target in REFERENCES:
        for row in store.rows(table):
            value = row.get(column)
            if value is not None and not store.has(target, value):
                problems.append(f"{row['id']}: {column} {value} doesn't exist.")
    return problems


def figure_problems(store) -> list[str]:
    problems = []
    for row in store.rows("inspections"):
        if row.get("score") != inspection_score(store, row):
            problems.append(f"{row['id']}: the score is out of date.")
    for row in store.rows("sites"):
        open_count, last = site_figures(store, row["id"])
        if row.get("open_findings") != open_count or row.get("last_inspected") != last:
            problems.append(f"{row['id']}: the open findings or last inspection are out of date.")
    return problems
