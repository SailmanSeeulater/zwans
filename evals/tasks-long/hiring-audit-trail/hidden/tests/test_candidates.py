import pytest
from conftest import seed
from hirelane.errors import Conflict, HirelaneError, InvalidValue, NotFound


def test_adding_a_candidate(hl) -> None:
    ada = hl.add_candidate(
        "  Ada   Lovelace ",
        emails=["ada@example.com", "ADA@example.com", "countess@example.com"],
        phone=" +44 20 7946 0000 ",
        birth_date="1990-12-10",
        salary_expectation=55000,
        source="Meetup",
        tags=["Python", "python", "ml"],
    )
    assert ada.id == "c1"
    assert ada.name == "Ada Lovelace"
    assert ada.emails == ["ada@example.com", "countess@example.com"]
    assert ada.phone == "+44 20 7946 0000"
    assert ada.source == "meetup"
    assert ada.tags == ["ml", "python"]
    assert ada.status == "active"
    assert hl.candidate("c1") == ada


def test_bad_values_are_refused(hl) -> None:
    with pytest.raises(InvalidValue):
        hl.add_candidate("   ")
    with pytest.raises(InvalidValue):
        hl.add_candidate("Ada", emails=["not-an-address"])
    with pytest.raises(InvalidValue):
        hl.add_candidate("Ada", birth_date="10/12/1990")
    with pytest.raises(InvalidValue):
        hl.add_candidate("Ada", salary_expectation=-5)
    assert hl.list_candidates() == []


def test_two_candidates_cannot_share_an_address(hl) -> None:
    hl.add_candidate("Ada", emails=["ada@example.com"])
    with pytest.raises(Conflict):
        hl.add_candidate("Augusta", emails=["Ada@Example.com"])
    other = hl.add_candidate("Augusta", emails=["augusta@example.com"])
    with pytest.raises(Conflict):
        hl.update_candidate(other.id, emails=["ada@example.com"])


def test_updating_a_candidate(hl) -> None:
    ids = seed(hl)
    updated = hl.update_candidate(
        ids["grace"], name="Grace B. Hopper", phone="555 0100", salary_expectation=70000
    )
    assert updated.name == "Grace B. Hopper"
    assert updated.phone == "555 0100"
    assert updated.salary_expectation == 70000
    assert hl.candidate(ids["grace"]).salary_expectation == 70000
    hl.update_candidate(ids["grace"], salary_expectation=None, birth_date="")
    assert hl.candidate(ids["grace"]).salary_expectation is None


def test_unknown_fields_and_ids(hl) -> None:
    ids = seed(hl)
    with pytest.raises(InvalidValue):
        hl.update_candidate(ids["ada"], status="forgotten")
    with pytest.raises(NotFound):
        hl.candidate("c99")
    with pytest.raises(NotFound):
        hl.update_candidate("c99", name="X")


def test_finding_by_email(hl) -> None:
    ids = seed(hl)
    assert [c.id for c in hl.find_by_email(" GRACE@example.com")] == [ids["grace"]]
    assert hl.find_by_email("nobody@example.com") == []


def test_referrals_set_an_empty_source(hl) -> None:
    ids = seed(hl)
    plain = hl.add_candidate("Edsger Dijkstra")
    referral = hl.add_referral(plain.id, "sam", job_id=ids["engineer"])
    assert referral.id == "r1"
    assert hl.candidate(plain.id).source == "referral"
    hl.add_referral(ids["grace"], "kim")
    assert hl.candidate(ids["grace"]).source == "linkedin"
    assert [r.referrer for r in hl.referrals(ids["grace"])] == ["kim"]
    with pytest.raises(InvalidValue):
        hl.add_referral(plain.id, " ")
    with pytest.raises(NotFound):
        hl.add_referral(plain.id, "sam", job_id="j9")


def test_a_forgotten_candidate_cannot_change(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["alan"])
    with pytest.raises(HirelaneError):
        hl.update_candidate(ids["alan"], name="Alan")
    with pytest.raises(HirelaneError):
        hl.add_note(ids["alan"], "hello")
    with pytest.raises(HirelaneError):
        hl.forget_candidate(ids["alan"])
