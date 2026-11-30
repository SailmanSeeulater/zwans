"""Formatting for the command line."""

import json
import sys

from hirelane.errors import InvalidValue
from hirelane.models import Application, Candidate, Interview, Job, Offer


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))


def parse_amount(text: str) -> int:
    """ "55,000" or "55000" -> 55000; "55k" -> 55000."""
    cleaned = text.strip().replace(",", "").replace("_", "")
    factor = 1
    if cleaned.lower().endswith("k"):
        cleaned, factor = cleaned[:-1], 1000
    if not cleaned.isdigit():
        raise InvalidValue(f"{text!r} is not a whole amount (like 55000 or 55k).")
    return int(cleaned) * factor


def job_line(job: Job) -> str:
    where = f"  {job.location}" if job.location else ""
    return f"{job.id:<5} {job.status:<7} {job.title}{where}"


def candidate_line(candidate: Candidate) -> str:
    email = candidate.primary_email or ""
    flag = "  (forgotten)" if candidate.forgotten else ""
    return f"{candidate.id:<6} {candidate.name:<28} {email}{flag}".rstrip()


def candidate_card(candidate: Candidate) -> list[str]:
    lines = [f"{candidate.name}  [{candidate.id}]"]
    for address in candidate.emails:
        lines.append(f"  email    {address}")
    if candidate.phone:
        lines.append(f"  phone    {candidate.phone}")
    if candidate.birth_date:
        lines.append(f"  born     {candidate.birth_date}")
    if candidate.address:
        lines.append(f"  address  {candidate.address}")
    if candidate.salary_expectation is not None:
        lines.append(f"  expects  {candidate.salary_expectation}")
    if candidate.source:
        lines.append(f"  source   {candidate.source}")
    if candidate.tags:
        lines.append(f"  tags     {', '.join(candidate.tags)}")
    if candidate.forgotten:
        lines.append("  forgotten")
    return lines


def application_line(application: Application) -> str:
    reason = f"  ({application.reject_reason})" if application.reject_reason else ""
    return (
        f"{application.id:<5} {application.candidate_id:<5} {application.job_id:<5} "
        f"{application.stage}{reason}"
    )


def interview_line(interview: Interview) -> str:
    return (
        f"{interview.id:<5} {interview.at}  {interview.application_id:<5} {interview.kind:<9} "
        f"{interview.interviewer:<12} {interview.status}"
    )


def offer_line(offer: Offer) -> str:
    return f"{offer.id:<5} {offer.application_id:<5} {offer.status:<9} start {offer.start_date}"
