"""The interview reminder job: for every scheduled interview starting within the next
`reminder_hours` (24 by default) that hasn't had a reminder, queue one to the candidate
and note the time on the interview (`reminded_at`), so each interview gets one reminder.
Rescheduling an interview clears `reminded_at`.

Reminders are bookkeeping, not an edit anyone would want to take back, so the job writes
straight to the store and isn't an undo step. It is audited, as `system:reminders`.
"""

from hirelane.clock import hours_between

ACTOR = "system:reminders"


def due_interviews(hl) -> list[dict]:
    now = hl.clock()
    due = []
    for row in hl.store.find("interviews", status="scheduled"):
        if row["reminded_at"] is not None:
            continue
        hours = hours_between(now, row["at"])
        if 0 <= hours <= hl.settings.reminder_hours:
            due.append(row)
    return due


def run_reminders(hl) -> list[str]:
    sent = []
    with hl.acting_as(ACTOR), hl.audited("interview.remind"):
        for row in due_interviews(hl):
            application = hl.store.get("applications", row["application_id"])
            if application is None:
                continue
            hl.notifier.queue(application["candidate_id"], "reminder", at=row["at"])
            row["reminded_at"] = hl.clock()
            hl.store.put("interviews", row)
            sent.append(row["id"])
    return sent
