"""Everything about one candidate as one JSON document (for a subject access request, or
to hand a candidate over to another system).

    {"candidate": {...}, "applications": [...], "interviews": [...], "scorecards": [...],
     "offers": [...], "notes": [...], "referrals": [...], "audit": [...]}

`audit` is the candidate's part of the audit trail, redacted as it is stored.
"""

import json


def candidate_document(hl, candidate_id: str) -> dict:
    candidate = hl.candidate(candidate_id)
    applications = hl.applications(candidate_id=candidate.id)
    interviews = [i for a in applications for i in hl.interviews(application_id=a.id)]
    scorecards = [s for i in interviews for s in hl.scorecards(interview_id=i.id)]
    offers = [o for a in applications for o in hl.offers(application_id=a.id)]
    return {
        "candidate": candidate.to_dict(),
        "applications": [application.to_dict() for application in applications],
        "interviews": [interview.to_dict() for interview in interviews],
        "scorecards": [scorecard.to_dict() for scorecard in scorecards],
        "offers": [offer.to_dict() for offer in offers],
        "notes": [note.to_dict() for note in hl.notes(candidate.id)],
        "referrals": [referral.to_dict() for referral in hl.referrals(candidate.id)],
        "audit": [entry.to_dict() for entry in hl.audit(candidate=candidate.id)],
    }


def candidate_json(hl, candidate_id: str) -> str:
    return json.dumps(candidate_document(hl, candidate_id), indent=2, ensure_ascii=False) + "\n"
