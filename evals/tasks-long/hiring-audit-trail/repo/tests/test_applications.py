import pytest
from conftest import seed
from hirelane.errors import Conflict, HirelaneError, InvalidMove, InvalidValue


def test_jobs(hl) -> None:
    job = hl.add_job(" Data  Analyst ", department="Insights", openings=2)
    assert (job.id, job.title, job.status, job.openings) == ("j1", "Data Analyst", "open", 2)
    hl.update_job(job.id, location="Leeds", openings=3)
    assert hl.job(job.id).location == "Leeds"
    closed = hl.close_job(job.id)
    assert closed.status == "closed" and closed.closed_at
    with pytest.raises(HirelaneError):
        hl.close_job(job.id)
    assert hl.reopen_job(job.id).closed_at is None
    assert [j.id for j in hl.list_jobs("open")] == [job.id]
    with pytest.raises(InvalidValue):
        hl.add_job("Analyst", openings=0)
    with pytest.raises(InvalidValue):
        hl.update_job(job.id, status="closed")


def test_applying(hl) -> None:
    ids = seed(hl)
    application = hl.application(ids["alan_engineer"])
    assert application.stage == "applied"
    assert [c.stage for c in application.stage_changes()] == ["applied"]
    with pytest.raises(Conflict):
        hl.apply(ids["alan"], ids["engineer"])
    hl.close_job(ids["analyst"])
    with pytest.raises(HirelaneError):
        hl.apply(ids["grace"], ids["analyst"])


def test_moving_through_the_pipeline(hl) -> None:
    ids = seed(hl)
    app = ids["alan_engineer"]
    hl.move(app, "screen")
    hl.move(app, "interview")
    hl.move(app, "screen")
    assert [c.stage for c in hl.application(app).stage_changes()] == [
        "applied",
        "screen",
        "interview",
        "screen",
    ]
    hl.move(app, "screen")
    assert len(hl.application(app).history) == 4
    with pytest.raises(InvalidMove):
        hl.move(app, "hired")
    with pytest.raises(InvalidMove):
        hl.move(app, "nowhere")


def test_rejecting_cancels_interviews_and_offers(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    rejected = hl.reject(ids["ada_analyst"], "not a fit")
    assert rejected.stage == "rejected"
    assert rejected.reject_reason == "not a fit"
    assert hl.interview(ids["interview"]).status == "cancelled"
    assert hl.offer(offer.id).status == "withdrawn"
    with pytest.raises(InvalidMove):
        hl.move(ids["ada_analyst"], "screen")
    with pytest.raises(HirelaneError):
        hl.reject(ids["ada_analyst"])


def test_bulk_reject_is_all_or_nothing(hl) -> None:
    ids = seed(hl)
    hl.withdraw(ids["alan_engineer"])
    with pytest.raises(HirelaneError):
        hl.bulk_reject([ids["grace_engineer"], ids["alan_engineer"]])
    assert hl.application(ids["grace_engineer"]).stage == "screen"
    done = hl.bulk_reject([ids["grace_engineer"], ids["ada_analyst"]], "position filled")
    assert [a.stage for a in done] == ["rejected", "rejected"]


def test_listing_and_the_board(hl) -> None:
    ids = seed(hl)
    assert [a.id for a in hl.applications(job_id=ids["engineer"])] == [
        ids["grace_engineer"],
        ids["alan_engineer"],
    ]
    assert [a.id for a in hl.applications(stage="screen")] == [ids["grace_engineer"]]
    board = hl.board(ids["engineer"])
    assert board["screen"] == [ids["grace_engineer"]]
    assert board["applied"] == [ids["alan_engineer"]]
    hl.move(ids["alan_engineer"], "screen")
    assert hl.board(ids["engineer"])["screen"] == [ids["grace_engineer"], ids["alan_engineer"]]
