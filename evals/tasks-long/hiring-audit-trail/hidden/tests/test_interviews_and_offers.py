import pytest
from conftest import seed
from hirelane.errors import Conflict, HirelaneError, InvalidValue


def test_scheduling_moves_the_application_forward(hl) -> None:
    ids = seed(hl)
    assert hl.application(ids["ada_analyst"]).stage == "interview"
    hl.move(ids["grace_engineer"], "offer")
    hl.schedule_interview(ids["grace_engineer"], "2026-03-06 10:00", "sam", kind="video")
    assert hl.application(ids["grace_engineer"]).stage == "offer"


def test_an_interviewer_cannot_be_in_two_places(hl) -> None:
    ids = seed(hl)
    with pytest.raises(Conflict):
        hl.schedule_interview(ids["alan_engineer"], "2026-03-05T14:30:00Z", "kim")
    later = hl.schedule_interview(ids["alan_engineer"], "2026-03-05T15:00:00Z", "kim")
    with pytest.raises(Conflict):
        hl.reschedule_interview(later.id, "2026-03-05T14:15:00Z")
    hl.cancel_interview(ids["interview"])
    hl.reschedule_interview(later.id, "2026-03-05T14:15:00Z")
    assert hl.interview(later.id).at == "2026-03-05T14:15:00Z"


def test_bad_interviews_are_refused(hl) -> None:
    ids = seed(hl)
    with pytest.raises(InvalidValue):
        hl.schedule_interview(ids["alan_engineer"], "tomorrow", "sam")
    with pytest.raises(InvalidValue):
        hl.schedule_interview(ids["alan_engineer"], "2026-03-07T10:00:00Z", "sam", kind="lunch")
    hl.complete_interview(ids["interview"])
    with pytest.raises(HirelaneError):
        hl.cancel_interview(ids["interview"])


def test_scorecards(hl) -> None:
    ids = seed(hl)
    card = hl.submit_scorecard(ids["interview"], "kim", 3, "yes", "Clear thinker")
    assert (card.id, card.rating, card.recommendation) == ("s1", 3, "yes")
    with pytest.raises(InvalidValue):
        hl.submit_scorecard(ids["interview"], "kim", 5, "yes")
    with pytest.raises(InvalidValue):
        hl.submit_scorecard(ids["interview"], "kim", 2, "maybe")


def test_merging_scorecards(hl) -> None:
    ids = seed(hl)
    first = hl.submit_scorecard(ids["interview"], "kim", 2, "no", "Slow start")
    second = hl.submit_scorecard(ids["interview"], "kim", 3, "yes", "Strong finish")
    merged = hl.merge_scorecards(first.id, second.id)
    assert merged.id == first.id
    assert (merged.rating, merged.recommendation) == (3, "yes")
    assert merged.comments == "Slow start\nStrong finish"
    assert [c.id for c in hl.scorecards(ids["interview"])] == [first.id]
    with pytest.raises(HirelaneError):
        hl.merge_scorecards(first.id, first.id)


def test_an_accepted_offer_hires_and_fills_the_job(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    assert offer.status == "draft"
    with pytest.raises(HirelaneError):
        hl.create_offer(ids["ada_analyst"], 61000, "2026-05-01")
    hl.send_offer(offer.id)
    assert hl.application(ids["ada_analyst"]).stage == "offer"
    hl.accept_offer(offer.id)
    assert hl.offer(offer.id).status == "accepted"
    assert hl.application(ids["ada_analyst"]).stage == "hired"
    assert hl.job(ids["analyst"]).status == "closed"


def test_a_job_with_openings_left_stays_open(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["grace_engineer"], 80000, "2026-06-01")
    hl.send_offer(offer.id)
    hl.accept_offer(offer.id)
    assert hl.job(ids["engineer"]).status == "open"


def test_declining_and_withdrawing(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["grace_engineer"], 80000, "2026-06-01")
    with pytest.raises(HirelaneError):
        hl.decline_offer(offer.id)
    hl.send_offer(offer.id)
    hl.decline_offer(offer.id)
    assert hl.offer(offer.id).status == "declined"
    assert hl.application(ids["grace_engineer"]).stage == "offer"
    again = hl.create_offer(ids["grace_engineer"], 85000, "2026-06-01")
    assert hl.withdraw_offer(again.id).status == "withdrawn"
    with pytest.raises(InvalidValue):
        hl.create_offer(ids["grace_engineer"], 0, "2026-06-01")
