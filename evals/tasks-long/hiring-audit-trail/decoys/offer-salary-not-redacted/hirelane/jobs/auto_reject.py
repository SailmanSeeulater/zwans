"""The stale-application job: rejects applications that have sat in `applied` for longer
than `stale_days` (30 by default) with the reason "stale". Each rejection queues the
usual email. The whole run is one undo step, audited as `system:auto-reject`."""

from hirelane.clock import days_between

ACTOR = "system:auto-reject"


def stale_applications(hl) -> list[str]:
    now = hl.clock()
    found = []
    for application in hl.applications(stage="applied"):
        if days_between(application.entered_stage_at, now) > hl.settings.stale_days:
            found.append(application.id)
    return found


def run_auto_reject(hl) -> list[str]:
    stale = stale_applications(hl)
    if not stale:
        return []
    with hl.acting_as(ACTOR), hl.operation("auto-reject", "application.auto_reject"):
        for application_id in stale:
            hl.applications_service.reject(application_id, "stale")
    return stale
