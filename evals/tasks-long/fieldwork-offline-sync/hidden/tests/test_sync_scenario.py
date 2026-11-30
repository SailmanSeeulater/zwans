"""Random histories on three replicas (edits, tags, answers, removals, bulk changes,
imports, undo, syncs, reopening), checked after every step against sync_model."""

import random

import pytest
import sync_model
from conftest import clock
from fieldbook import Fieldbook, sync
from fieldbook.errors import NothingToUndo
from fieldbook.io.csv_import import import_sites

NAMES = ["Alder", "Birch", "Cedar", "Damson", "Elm", "Fir", "Gorse", "Hazel"]
REGIONS = ["north", "south", "east"]
TAGS = ["red", "green", "blue"]
DAYS = ["2026-04-01", "2026-04-02", "2026-04-03"]
SEVERITIES = ["low", "medium", "high", "critical"]
ANSWERS = ["yes", "no", "n/a", None]
OPS = ["site", "rename", "region", "tag", "untag", "asset", "remove_site", "remove_asset",
       "inspection", "answer", "complete", "finding", "close", "bulk_close", "retag",
       "import", "undo", "sync", "reopen"]
WEIGHTS = [4, 3, 2, 3, 3, 3, 1, 1, 3, 5, 2, 3, 3, 1, 2, 1, 3, 4, 1]
REPLICAS = ("tab1", "tab2", "tab3")


def start(folder):
    base = Fieldbook.open(folder / "tab1.json", clock=clock(), replica="tab1")
    template = base.add_template(
        "Walk round", ["q1: Gates locked", "q2: Lights work", "q3: Floors clear"]
    )
    base.save()
    books = {"tab1": base}
    for name in REPLICAS[1:]:
        books[name] = base.clone(folder / f"{name}.json", name)
    model = {name: sync_model.Replica(name, base.counter) for name in REPLICAS}
    return books, model, template.id


def check(fb: Fieldbook, model: sync_model.Replica) -> None:
    assert fb.counter == model.counter
    assert [s.id for s in fb.sites()] == model.ids("sites")
    for key, record in model.records["sites"].items():
        site = fb.site(key)
        assert (site.name, site.region) == (record["f"]["name"], record["f"]["region"]), key
        assert site.tags == model.tags("sites", key), key
        assert (site.open_findings, site.last_inspected) == model.site_figures(key), key
    assert [a.id for a in fb.assets()] == model.ids("assets")
    for key, record in model.records["assets"].items():
        asset = fb.asset(key)
        assert (asset.site_id, asset.name) == (record["f"]["site_id"], record["f"]["name"])
        assert asset.tags == model.tags("assets", key), key
    assert [i.id for i in fb.inspections()] == model.ids("inspections")
    for key, record in model.records["inspections"].items():
        inspection = fb.inspection(key)
        assert inspection.answers == record["f"]["answers"], key
        assert (inspection.status, inspection.completed_on) == (
            record["f"]["status"],
            record["f"]["completed_on"],
        ), key
        assert inspection.score == model.score(key), key
    assert [f.id for f in fb.findings()] == model.ids("findings")
    for key, record in model.records["findings"].items():
        finding = fb.finding(key)
        assert (finding.status, finding.severity, finding.closed_on) == (
            record["f"]["status"],
            record["f"]["severity"],
            record["f"]["closed_on"],
        ), key
    open_ids = [k for k in model.ids("findings")
                if model.records["findings"][k]["f"]["status"] == "open"]
    assert fb.open_findings() == open_ids


def step(op: str, rng: random.Random, fb: Fieldbook, m: sync_model.Replica, template: str):
    """Do `op` on one replica and its model; returns False if it didn't apply."""
    sites, assets = m.ids("sites"), m.ids("assets")
    inspections, findings = m.ids("inspections"), m.ids("findings")
    m.begin()
    if op == "site":
        name, region = rng.choice(NAMES), rng.choice(REGIONS)
        tags = sorted(rng.sample(TAGS, rng.randint(0, 2)))
        key = fb.add_site(name, region=region, tags=tags).id
        assert key == m.create("sites", {"name": name, "region": region}, tags)
    elif op in ("rename", "region") and sites:
        key = rng.choice(sites)
        field, value = ("name", rng.choice(NAMES)) if op == "rename" else (
            "region", rng.choice(REGIONS))
        fb.update_site(key, **{field: value})
        m.set("sites", key, field, value)
    elif op in ("tag", "untag") and (sites or assets):
        table, key = rng.choice([("sites", k) for k in sites] + [("assets", k) for k in assets])
        tag = rng.choice(TAGS)
        if op == "tag":
            fb.tag(key, tag)
            m.retag(table, key, add=[tag])
        else:
            fb.untag(key, tag)
            m.retag(table, key, remove=[tag])
    elif op == "asset" and sites:
        site, name = rng.choice(sites), rng.choice(NAMES) + " pump"
        tags = sorted(rng.sample(TAGS, rng.randint(0, 1)))
        key = fb.add_asset(site, name, tags=tags).id
        assert key == m.create("assets", {"site_id": site, "name": name}, tags)
    elif op == "remove_site" and sites:
        key = rng.choice(sites)
        fb.remove_site(key)
        m.delete("sites", key)
    elif op == "remove_asset" and assets:
        key = rng.choice(assets)
        fb.remove_asset(key)
        m.delete("assets", key)
    elif op == "inspection" and sites:
        site = rng.choice(sites)
        mine = [k for k in assets if m.records["assets"][k]["f"]["site_id"] == site]
        asset = rng.choice([None, *mine])
        key = fb.schedule(site, template, asset_id=asset).id
        fields = {"site_id": site, "asset_id": asset, "status": "planned", "completed_on": None}
        assert key == m.create("inspections", fields)
    elif op == "answer" and inspections:
        key, question = rng.choice(inspections), rng.choice(sync_model.QUESTIONS)
        value = rng.choice(ANSWERS)
        fb.answer(key, question, value)
        m.answer(key, question, value)
    elif op == "complete" and inspections:
        key = rng.choice(inspections)
        if m.records["inspections"][key]["f"]["status"] == "planned":
            day = rng.choice(DAYS)
            fb.complete_inspection(key, on=day)
            m.set("inspections", key, "status", "done")
            m.set("inspections", key, "completed_on", day)
        else:
            fb.reopen_inspection(key)
            m.set("inspections", key, "status", "planned")
            m.set("inspections", key, "completed_on", None)
    elif op == "finding" and inspections:
        inspection = rng.choice(inspections)
        site = m.records["inspections"][inspection]["f"]["site_id"]
        severity = rng.choice(SEVERITIES)
        key = fb.add_finding(inspection, "Problem " + rng.choice(NAMES), severity=severity).id
        fields = {"inspection_id": inspection, "site_id": site, "severity": severity,
                  "status": "open", "closed_on": None}
        assert key == m.create("findings", fields)
    elif op == "close" and findings:
        key = rng.choice(findings)
        if m.records["findings"][key]["f"]["status"] == "open":
            day = rng.choice(DAYS)
            fb.close_finding(key, on=day)
            m.set("findings", key, "status", "closed")
            m.set("findings", key, "closed_on", day)
        else:
            fb.reopen_finding(key)
            m.set("findings", key, "status", "open")
            m.set("findings", key, "closed_on", None)
    elif op == "bulk_close" and sites:
        site, day = rng.choice(sites), rng.choice(DAYS)
        closed = fb.close_findings(site_id=site, on=day)
        expected = [k for k in findings if m.records["findings"][k]["f"]["site_id"] == site
                    and m.records["findings"][k]["f"]["status"] == "open"]
        assert closed == expected
        for key in expected:
            m.set("findings", key, "status", "closed")
            m.set("findings", key, "closed_on", day)
    elif op == "retag" and (sites or assets):
        pool = [("sites", k) for k in sites] + [("assets", k) for k in assets]
        chosen = rng.sample(pool, min(len(pool), rng.randint(1, 3)))
        add, remove = rng.sample(TAGS, 2)
        fb.retag([key for _, key in chosen], add=[add], remove=[remove])
        for table, key in chosen:
            m.retag(table, key, add=[add], remove=[remove])
    elif op == "import" and sites:
        key, region = rng.choice(sites), rng.choice(REGIONS)
        name = rng.choice(NAMES)
        result = import_sites(fb, f"id,name,region\n{key},,{region}\n,{name},north\n")
        m.set("sites", key, "region", region)
        assert result.created == [m.create("sites", {"name": name, "region": "north"})]
    else:
        m.end()
        return False
    m.end()
    return True


def test_a_model_replica_counts_like_the_readme() -> None:
    m = sync_model.Replica("tab1", 0)
    m.begin()
    key = m.create("sites", {"name": "A", "region": "north"}, ["red"])
    m.end()
    m.begin()
    m.set("sites", key, "name", "A")
    m.end()
    assert m.counter == 1
    assert key == "s1.tab1"


@pytest.mark.parametrize("seed", range(10))
def test_random_histories_match_the_model(tmp_path, seed: int) -> None:
    rng = random.Random(seed)
    books, model, template = start(tmp_path)
    for _ in range(120):
        op = rng.choices(OPS, WEIGHTS)[0]
        name = rng.choice(REPLICAS)
        fb, m = books[name], model[name]
        if op == "undo":
            if m.undo_last():
                fb.undo()
            else:
                with pytest.raises(NothingToUndo):
                    fb.undo()
        elif op == "sync":
            other = rng.choice([r for r in REPLICAS if r != name])
            expected = sync_model.sync(m, model[other])
            assert sync(fb, books[other]) == expected
        elif op == "reopen":
            fb.save()
            books[name] = Fieldbook.open(tmp_path / f"{name}.json", clock=clock())
        elif not step(op, rng, fb, m, template):
            continue
        for replica in REPLICAS:
            check(books[replica], model[replica])
