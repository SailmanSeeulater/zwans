import csv
import io
import json

import pytest
from conftest import seed
from fieldbook.errors import ImportProblem
from fieldbook.io.calendar import calendar_text
from fieldbook.io.csv_export import assets_csv, findings_csv, sites_csv
from fieldbook.io.csv_import import import_assets, import_sites
from fieldbook.io.json_export import export_site, site_document
from fieldbook.io.text_report import inspection_report


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def test_importing_sites_creates_and_updates(fb) -> None:
    ids = seed(fb)
    text = (
        "id,name,region,tags\n"
        f"{ids['harbour']},,east,coastal\n"
        ",Old mill,south,heritage;listed\n"
        ",Pier,north,\n"
    )
    result = import_sites(fb, text)
    assert result.updated == [ids["harbour"]]
    assert len(result.created) == 2
    harbour = fb.site(ids["harbour"])
    assert (harbour.name, harbour.region, harbour.tags) == ("Harbour depot", "east",
                                                            ["coastal", "port"])
    mill = fb.site(result.created[0])
    assert mill.tags == ["heritage", "listed"]
    assert [s.name for s in fb.sites()][-2:] == ["Old mill", "Pier"]


def test_an_import_is_one_undo_step(fb) -> None:
    seed(fb)
    import_sites(fb, "name\nA\nB\nC\n")
    assert len(fb.sites()) == 5
    assert fb.undo() == "import sites"
    assert len(fb.sites()) == 2


def test_unchanged_rows_are_reported(fb) -> None:
    ids = seed(fb)
    result = import_sites(fb, f"id,region\n{ids['harbour']},north\n")
    assert result.unchanged == [ids["harbour"]]


def test_an_unknown_id_stops_the_import(fb) -> None:
    seed(fb)
    with pytest.raises(ImportProblem) as caught:
        import_sites(fb, "id,name\ns77,Ghost\n")
    assert caught.value.line == 2


def test_importing_assets_by_site_name(fb) -> None:
    ids = seed(fb)
    result = import_assets(fb, "site,name,kind,serial\nhill school,Gym door,door,FD-8\n")
    asset = fb.asset(result.created[0])
    assert (asset.site_id, asset.kind, asset.serial) == (ids["school"], "door", "FD-8")
    assert fb.search("gym")[0].id == asset.id


def test_an_imported_serial_must_be_new(fb) -> None:
    seed(fb)
    with pytest.raises(ImportProblem):
        import_assets(fb, "site,name,serial\nHill school,Copy,bx-100\n")


def test_sites_export_imports_back(fb) -> None:
    ids = seed(fb)
    exported = rows(sites_csv(fb))
    assert [row["id"] for row in exported] == [ids["harbour"], ids["school"]]
    assert exported[0]["open_findings"] == "2"
    result = import_sites(fb, sites_csv(fb))
    assert result.unchanged == [ids["harbour"], ids["school"]]


def test_findings_export(fb) -> None:
    ids = seed(fb)
    exported = rows(findings_csv(fb, status="open"))
    assert [row["id"] for row in exported] == [ids["leak"], ids["sign"], ids["stuck"]]
    assert exported[0]["site_name"] == "Harbour depot"
    assert exported[0]["tags"] == "plumbing"


def test_assets_export(fb) -> None:
    ids = seed(fb)
    exported = rows(assets_csv(fb))
    assert [(row["id"], row["site"]) for row in exported] == [
        (ids["burner"], ids["harbour"]),
        (ids["door"], ids["school"]),
    ]


def test_site_document(fb) -> None:
    ids = seed(fb)
    document = site_document(fb, ids["harbour"])
    assert document["site"]["open_findings"] == 2
    assert [a["id"] for a in document["assets"]] == [ids["burner"]]
    inspection = document["inspections"][0]
    assert inspection["score"] == 67
    assert [f["id"] for f in inspection["findings"]] == [ids["leak"], ids["sign"]]
    assert inspection["findings"][0]["photos"][0]["filename"] == "leak.jpg"
    assert json.loads(export_site(fb, ids["harbour"])) == document


def test_inspection_report(fb) -> None:
    ids = seed(fb)
    text = inspection_report(fb, ids["first"])
    assert text.startswith("Inspection report\n")
    assert "Score: 67%" in text
    assert "[high] Leak at the return pipe" in text
    assert "photo leak.jpg - Return pipe" in text


def test_calendar_lists_planned_inspections(fb) -> None:
    ids = seed(fb)
    text = calendar_text(fb)
    assert f"UID:{ids['second']}@fieldbook" in text
    assert f"UID:{ids['first']}@fieldbook" not in text
    assert "DTSTART;VALUE=DATE:20260304" in text
