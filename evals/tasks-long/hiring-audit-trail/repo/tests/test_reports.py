from conftest import seed
from hirelane import reports
from hirelane.clock import FixedClock
from hirelane.hirelane import Hirelane


def test_funnel(hl) -> None:
    ids = seed(hl)
    hl.move(ids["alan_engineer"], "screen")
    hl.move(ids["alan_engineer"], "applied")
    hl.reject(ids["alan_engineer"])
    result = reports.funnel(hl)
    by_stage = {row.stage: (row.reached, row.went_on) for row in result.rows}
    assert by_stage["applied"] == (3, 3)
    assert by_stage["screen"] == (2, 0)
    assert by_stage["interview"] == (1, 0)
    assert result.rejected == 1
    assert reports.funnel(hl, ids["analyst"]).to_dict()["stages"]["interview"]["reached"] == 1
    text = reports.render_funnel(result)
    assert text.splitlines()[0].split() == ["stage", "reached", "went", "on", "rate"]


def test_time_in_stage() -> None:
    clock = FixedClock("2026-03-01T09:00:00Z")
    hl = Hirelane.memory(clock=clock)
    job = hl.add_job("Analyst")
    candidate = hl.add_candidate("Ada")
    application = hl.apply(candidate.id, job.id)
    clock.advance(days=2)
    hl.move(application.id, "screen")
    clock.advance(days=4)
    rows = {row.stage: row for row in reports.time_in_stage(hl)}
    assert rows["applied"].average_days == 2
    assert rows["screen"].average_days == 4
    assert rows["offer"].average_days is None


def test_sources(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["grace_engineer"], 80000, "2026-06-01")
    hl.send_offer(offer.id)
    hl.accept_offer(offer.id)
    rows = reports.sources(hl)
    assert rows[0].source == "linkedin" and rows[0].hires == 1
    assert {row.source for row in rows} == {"linkedin", "meetup", "referral"}


def test_interviewers(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes")
    hl.submit_scorecard(ids["interview"], "kim", 4, "strong_yes")
    hl.complete_interview(ids["interview"])
    (row,) = reports.interviewers(hl)
    assert (row.interviewer, row.done, row.scorecards, row.average_rating) == ("kim", 1, 2, 3.5)


def test_openings(hl) -> None:
    ids = seed(hl)
    rows = {row.job_id: row for row in reports.openings(hl)}
    assert rows[ids["engineer"]].by_stage == {"applied": 1, "screen": 1, "interview": 0, "offer": 0}
    assert "Backend Engineer" in reports.render_openings(list(rows.values()))
