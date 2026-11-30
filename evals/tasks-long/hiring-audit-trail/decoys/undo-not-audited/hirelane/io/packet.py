"""The candidate packet: a plain-text summary of one candidate for the hiring panel.

    Ada Lovelace [c1]
    Email: ada@example.com
    ...

    Applications
      a1  Analyst (j1)  interview  applied 2026-03-01
        applied 2026-03-01T09:00:00Z -> screen 2026-03-02T10:00:00Z -> ...

    Interviews
      i1  2026-03-05T14:00:00Z  onsite  kim  done
        s1  kim  3/4  yes  "Clear thinker"

    Offers
      o1  a1  draft  start 2026-05-01

    Notes
      n1  2026-03-01T09:00:00Z  Met at the meetup

    History
      1 2026-03-01T09:00:00Z sam candidate.create candidate:c1 created emails,name,...

Sections with nothing in them are left out. The salary expectation and offer salaries are
not shown; the packet goes to the whole panel.
"""

from hirelane.audit import audit_line


def candidate_packet(hl, candidate_id: str) -> str:
    candidate = hl.candidate(candidate_id)
    lines = [f"{candidate.name} [{candidate.id}]"]
    for address in candidate.emails:
        lines.append(f"Email: {address}")
    if candidate.phone:
        lines.append(f"Phone: {candidate.phone}")
    if candidate.source:
        lines.append(f"Source: {candidate.source}")
    if candidate.tags:
        lines.append(f"Tags: {', '.join(candidate.tags)}")
    if candidate.forgotten:
        lines.append("(forgotten)")

    applications = hl.applications(candidate_id=candidate.id)
    if applications:
        lines += ["", "Applications"]
        for application in applications:
            job = hl.job(application.job_id)
            lines.append(
                f"  {application.id}  {job.title} ({job.id})  {application.stage}  "
                f"applied {application.applied_at[:10]}"
            )
            steps = " -> ".join(f"{c.stage} {c.at}" for c in application.stage_changes())
            lines.append(f"    {steps}")

    interviews = [i for a in applications for i in hl.interviews(application_id=a.id)]
    if interviews:
        lines += ["", "Interviews"]
        for interview in interviews:
            lines.append(
                f"  {interview.id}  {interview.at}  {interview.kind}  {interview.interviewer}  "
                f"{interview.status}"
            )
            for card in hl.scorecards(interview_id=interview.id):
                comment = card.comments.splitlines()[0] if card.comments else ""
                lines.append(
                    f"    {card.id}  {card.interviewer}  {card.rating}/4  "
                    f"{card.recommendation}  {comment!r}".rstrip()
                )

    offers = [o for a in applications for o in hl.offers(application_id=a.id)]
    if offers:
        lines += ["", "Offers"]
        for offer in offers:
            lines.append(
                f"  {offer.id}  {offer.application_id}  {offer.status}  start {offer.start_date}"
            )

    notes = hl.notes(candidate.id)
    if notes:
        lines += ["", "Notes"]
        for note in notes:
            lines.append(f"  {note.id}  {note.at}  {note.text}")

    entries = hl.audit(candidate=candidate.id)
    if entries:
        lines += ["", "History"]
        lines += [f"  {audit_line(entry)}" for entry in entries]
    return "\n".join(lines) + "\n"
