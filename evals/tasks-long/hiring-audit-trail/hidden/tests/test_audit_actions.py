"""Every operation's action, and which records it writes entries for, in which order.

The seeded world (see conftest.seed): jobs j1 (analyst, 1 opening) and j2 (engineer, 2);
candidates c1 Ada, c2 Grace, c3 Alan; applications a1 (Ada, j1, interview), a2 (Grace, j2,
screen), a3 (Alan, j2, applied); interview i1 on a1; note n1 on Ada.
"""

import pytest
from conftest import last_op, seed, summary


def _offer_sent(hl, ids, application="ada_analyst"):
    offer = hl.create_offer(ids[application], 60000, "2026-05-01")
    hl.send_offer(offer.id)
    return offer.id


def _two_cards(hl, ids):
    first = hl.submit_scorecard(ids["interview"], "kim", 2, "no")
    second = hl.submit_scorecard(ids["interview"], "kim", 3, "yes")
    hl.merge_scorecards(first.id, second.id)


def _referral_sets_source(hl, ids):
    plain = hl.add_candidate("Edsger Dijkstra")
    hl.add_referral(plain.id, "sam")


CASES = {
    "add job": (lambda hl, ids: hl.add_job("Designer"), "job.create", [("job", "j3", "created")]),
    "update job": (
        lambda hl, ids: hl.update_job(ids["engineer"], location="Leeds"),
        "job.update",
        [("job", "j2", "updated")],
    ),
    "close job": (
        lambda hl, ids: hl.close_job(ids["engineer"]),
        "job.close",
        [("job", "j2", "updated")],
    ),
    "reopen job": (
        lambda hl, ids: (hl.close_job(ids["engineer"]), hl.reopen_job(ids["engineer"])),
        "job.reopen",
        [("job", "j2", "updated")],
    ),
    "add candidate": (
        lambda hl, ids: hl.add_candidate("Edsger Dijkstra"),
        "candidate.create",
        [("candidate", "c4", "created")],
    ),
    "update candidate": (
        lambda hl, ids: hl.update_candidate(ids["grace"], name="Grace B. Hopper"),
        "candidate.update",
        [("candidate", "c2", "updated")],
    ),
    "tag": (
        lambda hl, ids: hl.tag(ids["grace"], "navy"),
        "candidate.tag",
        [("candidate", "c2", "updated")],
    ),
    "bulk tag skips those who have it": (
        lambda hl, ids: hl.bulk_tag([ids["alan"], ids["ada"], ids["grace"]], "python"),
        "candidate.tag",
        [("candidate", "c2", "updated"), ("candidate", "c3", "updated")],
    ),
    "untag": (
        lambda hl, ids: hl.untag(ids["ada"], "python"),
        "candidate.untag",
        [("candidate", "c1", "updated")],
    ),
    "forget without notes": (
        lambda hl, ids: hl.forget_candidate(ids["alan"]),
        "candidate.forget",
        [("candidate", "c3", "updated")],
    ),
    "forget with notes": (
        lambda hl, ids: hl.forget_candidate(ids["ada"]),
        "candidate.forget",
        [("candidate", "c1", "updated"), ("note", "n1", "deleted")],
    ),
    "apply": (
        lambda hl, ids: hl.apply(ids["grace"], ids["analyst"]),
        "application.create",
        [("application", "a4", "created")],
    ),
    "move": (
        lambda hl, ids: hl.move(ids["alan_engineer"], "screen"),
        "application.move",
        [("application", "a3", "updated")],
    ),
    "reject cancels the interview": (
        lambda hl, ids: hl.reject(ids["ada_analyst"]),
        "application.reject",
        [("application", "a1", "updated"), ("interview", "i1", "updated")],
    ),
    "reject withdraws the offer": (
        lambda hl, ids: (hl.create_offer(ids["ada_analyst"], 1, "2026-05-01"), hl.reject(ids["ada_analyst"])),
        "application.reject",
        [
            ("application", "a1", "updated"),
            ("interview", "i1", "updated"),
            ("offer", "o1", "updated"),
        ],
    ),
    "bulk reject": (
        lambda hl, ids: hl.bulk_reject([ids["alan_engineer"], ids["grace_engineer"]]),
        "application.reject",
        [("application", "a2", "updated"), ("application", "a3", "updated")],
    ),
    "withdraw": (
        lambda hl, ids: hl.withdraw(ids["alan_engineer"]),
        "application.withdraw",
        [("application", "a3", "updated")],
    ),
    "schedule moves the application": (
        lambda hl, ids: hl.schedule_interview(ids["alan_engineer"], "2026-03-09T10:00:00Z", "sam"),
        "interview.schedule",
        [("application", "a3", "updated"), ("interview", "i2", "created")],
    ),
    "schedule without a move": (
        lambda hl, ids: hl.schedule_interview(ids["ada_analyst"], "2026-03-09T10:00:00Z", "sam"),
        "interview.schedule",
        [("interview", "i2", "created")],
    ),
    "reschedule": (
        lambda hl, ids: hl.reschedule_interview(ids["interview"], "2026-03-06T14:00:00Z"),
        "interview.reschedule",
        [("interview", "i1", "updated")],
    ),
    "cancel interview": (
        lambda hl, ids: hl.cancel_interview(ids["interview"]),
        "interview.cancel",
        [("interview", "i1", "updated")],
    ),
    "complete interview": (
        lambda hl, ids: hl.complete_interview(ids["interview"]),
        "interview.complete",
        [("interview", "i1", "updated")],
    ),
    "submit scorecard": (
        lambda hl, ids: hl.submit_scorecard(ids["interview"], "kim", 3, "yes"),
        "scorecard.submit",
        [("scorecard", "s1", "created")],
    ),
    "merge scorecards": (
        _two_cards,
        "scorecard.merge",
        [("scorecard", "s1", "updated"), ("scorecard", "s2", "deleted")],
    ),
    "create offer": (
        lambda hl, ids: hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01"),
        "offer.create",
        [("offer", "o1", "created")],
    ),
    "send offer moves the application": (
        _offer_sent,
        "offer.send",
        [("application", "a1", "updated"), ("offer", "o1", "updated")],
    ),
    "accept offer fills the job": (
        lambda hl, ids: hl.accept_offer(_offer_sent(hl, ids)),
        "offer.accept",
        [("job", "j1", "updated"), ("application", "a1", "updated"), ("offer", "o1", "updated")],
    ),
    "accept offer with openings left": (
        lambda hl, ids: hl.accept_offer(_offer_sent(hl, ids, "grace_engineer")),
        "offer.accept",
        [("application", "a2", "updated"), ("offer", "o1", "updated")],
    ),
    "decline offer": (
        lambda hl, ids: hl.decline_offer(_offer_sent(hl, ids)),
        "offer.decline",
        [("offer", "o1", "updated")],
    ),
    "withdraw offer": (
        lambda hl, ids: hl.withdraw_offer(_offer_sent(hl, ids)),
        "offer.withdraw",
        [("offer", "o1", "updated")],
    ),
    "add note": (
        lambda hl, ids: hl.add_note(ids["grace"], "Navy background"),
        "note.add",
        [("note", "n2", "created")],
    ),
    "edit note": (
        lambda hl, ids: hl.edit_note("n1", "Met at PyData London"),
        "note.edit",
        [("note", "n1", "updated")],
    ),
    "delete note": (
        lambda hl, ids: hl.delete_note("n1"),
        "note.delete",
        [("note", "n1", "deleted")],
    ),
    "add referral": (
        lambda hl, ids: hl.add_referral(ids["alan"], "sam", ids["engineer"]),
        "referral.add",
        [("referral", "r1", "created")],
    ),
    "referral that sets the source": (
        _referral_sets_source,
        "referral.add",
        [("candidate", "c4", "updated"), ("referral", "r1", "created")],
    ),
    "undo": (
        lambda hl, ids: (hl.move(ids["alan_engineer"], "screen"), hl.undo()),
        "undo",
        [("application", "a3", "updated")],
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_each_operation_has_its_action_and_records(hl, name) -> None:
    act, action, expected = CASES[name]
    ids = seed(hl)
    act(hl, ids)
    entries = last_op(hl)
    assert summary(entries) == expected
    assert {entry.action for entry in entries} == {action}


def test_side_effects_carry_the_operations_action_and_candidate(hl) -> None:
    ids = seed(hl)
    offer_id = _offer_sent(hl, ids)
    hl.accept_offer(offer_id)
    job, application, offer = last_op(hl)
    assert job.candidate is None
    assert application.candidate == ids["ada"]
    assert offer.candidate == ids["ada"]
    assert job.diff["status"] == ["open", "closed"]
    assert application.diff["stage"] == ["offer", "hired"]
    assert offer.diff["status"] == ["sent", "accepted"]


def test_candidate_is_worked_out_for_every_kind_of_record(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 2, "no")
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes")
    hl.merge_scorecards("s1", "s2")
    hl.add_referral(ids["grace"], "sam")
    by_record = {}
    for entry in hl.audit():
        by_record.setdefault(entry.record_id, set()).add(entry.candidate)
    assert by_record["j1"] == by_record["j2"] == {None}
    assert by_record["c1"] == by_record["a1"] == by_record["i1"] == {ids["ada"]}
    assert by_record["s1"] == by_record["s2"] == by_record["n1"] == {ids["ada"]}
    assert by_record["a2"] == by_record["r1"] == {ids["grace"]}
    assert by_record["a3"] == {ids["alan"]}


def test_records_are_ordered_by_type_then_by_number(hl) -> None:
    job = hl.add_job("Analyst", openings=20)
    applications = []
    for number in range(11):
        candidate = hl.add_candidate(f"Person {number}")
        applications.append(hl.apply(candidate.id, job.id).id)
    hl.bulk_reject(list(reversed(applications)))
    entries = last_op(hl)
    assert [entry.record_id for entry in entries] == [f"a{n}" for n in range(1, 12)]
    seqs = [entry.seq for entry in entries]
    assert seqs == list(range(seqs[0], seqs[0] + 11))
