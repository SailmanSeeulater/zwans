from fieldbook import Fieldbook


def setup(cli) -> dict[str, str]:
    site = cli.data("site", "add", "Harbour depot", "--region", "north", "--tag", "port")
    asset = cli.data("asset", "add", site["id"], "Boiler 1", "--serial", "BX-100")
    template = cli.data("template", "add", "Boiler room", "--question", "valve: Valve works",
                        "--question", "leaks: No leaks")
    kim = cli.data("inspector", "add", "Kim Novak")
    inspection = cli.data("inspection", "plan", site["id"], template["id"], "--asset",
                          asset["id"], "--inspector", kim["id"], "--date", "2026-03-02")
    finding = cli.data("finding", "add", inspection["id"], "Leak at the return pipe",
                       "--severity", "high")
    return {"site": site["id"], "asset": asset["id"], "template": template["id"],
            "kim": kim["id"], "inspection": inspection["id"], "finding": finding["id"]}


def test_commands_change_the_file(cli) -> None:
    ids = setup(cli)
    fb = Fieldbook.open(cli.path)
    assert fb.site(ids["site"]).tags == ["port"]
    assert fb.finding(ids["finding"]).severity == "high"


def test_answering_and_completing(cli) -> None:
    ids = setup(cli)
    shown = cli.data("inspection", "answer", ids["inspection"], "valve=yes", "leaks=no")
    assert shown["score"] == 50
    done = cli.data("inspection", "complete", ids["inspection"], "--on", "2026-03-02")
    assert done["status"] == "done"
    assert cli.data("site", "show", ids["site"])["last_inspected"] == "2026-03-02"


def test_listing_and_showing(cli) -> None:
    ids = setup(cli)
    assert [s["id"] for s in cli.data("site", "list")] == [ids["site"]]
    code, out, _ = cli("site", "show", ids["site"])
    assert code == 0 and "Harbour depot" in out
    assert [f["id"] for f in cli.data("finding", "list", "--open")] == [ids["finding"]]


def test_tags_and_search(cli) -> None:
    ids = setup(cli)
    assert cli.data("tag", ids["asset"], "gas")["tags"] == ["gas"]
    hits = cli.data("search", "boiler")
    assert [(h["kind"], h["id"]) for h in hits] == [("asset", ids["asset"])]
    assert cli.data("tagged", "gas") == [ids["asset"]]


def test_closing_findings(cli) -> None:
    ids = setup(cli)
    assert cli.data("finding", "close-all", "--site", ids["site"])["closed"] == [ids["finding"]]
    assert cli.data("site", "show", ids["site"])["open_findings"] == 0


def test_undo_and_history(cli) -> None:
    ids = setup(cli)
    cli("site", "edit", ids["site"], "--name", "Quay depot")
    assert cli.data("history")[0]["label"] == "update site"
    assert cli.data("undo") == {"undone": "update site"}
    assert cli.data("site", "show", ids["site"])["name"] == "Harbour depot"


def test_import_and_export(cli, tmp_path) -> None:
    setup(cli)
    source = tmp_path / "sites.csv"
    source.write_text("name,region\nOld mill,south\n", "utf-8")
    result = cli.data("import", "sites", str(source))
    assert len(result["created"]) == 1
    code, out, _ = cli("export", "sites")
    assert code == 0 and "Old mill" in out


def test_errors_exit_non_zero(cli) -> None:
    setup(cli)
    code, _, err = cli("site", "show", "s99")
    assert code != 0 and "error" in err
    code, _, _ = cli("site", "show", "nonsense")
    assert code != 0


def test_reports(cli) -> None:
    ids = setup(cli)
    rows = cli.data("report", "findings")
    assert rows[0]["site"] == ids["site"] and rows[0]["high"] == 1
    assert cli.data("report", "sites")[0]["planned"] == 1


def test_backup_and_restore(cli) -> None:
    ids = setup(cli)
    backup = cli.data("backup")["backup"]
    cli("site", "remove", ids["site"])
    assert cli.data("site", "list") == []
    code, _, err = cli("restore", backup, "--as", "restored")
    assert code == 0, err
    assert [s["id"] for s in cli.data("site", "list")] == [ids["site"]]


def test_settings(cli) -> None:
    setup(cli)
    assert cli.data("settings", "home_region", "south") == {"home_region": "south"}
    assert cli.data("site", "list") == []
    assert len(cli.data("site", "list", "--all")) == 1


def test_check_finds_nothing_wrong(cli) -> None:
    setup(cli)
    assert cli.data("check") == {"problems": []}
