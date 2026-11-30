"""A printable report of one inspection: the site, each question with its answer, the score
and the findings with their photos."""

from fieldbook.models import Template
from fieldbook.text import shorten

WIDTH = 72


def _line(char: str = "-") -> str:
    return char * WIDTH


def inspection_report(fb, inspection_id: str) -> str:
    inspection = fb.inspection(inspection_id)
    site = fb.site(inspection.site_id)
    template: Template = fb.template(inspection.template_id)
    title = fb.setting("report_title")
    lines = [title, _line("="), f"Site:       {site.name} ({site.id})"]
    if site.address:
        lines.append(f"Address:    {site.address}")
    if inspection.asset_id:
        asset = fb.asset(inspection.asset_id)
        lines.append(f"Asset:      {asset.name} ({asset.id})")
    if inspection.inspector_id:
        lines.append(f"Inspector:  {fb.inspector(inspection.inspector_id).name}")
    lines.append(f"Checklist:  {template.name}")
    lines.append(f"Scheduled:  {inspection.scheduled or '-'}")
    lines.append(f"Status:     {inspection.status}"
                 + (f" on {inspection.completed_on}" if inspection.completed_on else ""))
    lines.append(_line())
    for number, question in enumerate(template.questions, start=1):
        answer = inspection.answers.get(question.key)
        shown = "-" if answer is None else str(answer)
        lines.append(f"{number:>2}. {shorten(question.text, WIDTH - 16):<{WIDTH - 16}} {shown}")
    lines.append(_line())
    score = "-" if inspection.score is None else f"{inspection.score}%"
    lines.append(f"Score: {score}")
    findings = fb.findings(inspection_id=inspection_id)
    lines.append(f"Findings: {len(findings)}")
    for finding in findings:
        lines.append(f"  [{finding.severity}] {finding.title} ({finding.id}, {finding.status})")
        for photo in fb.photos(finding.id):
            caption = f" - {photo.caption}" if photo.caption else ""
            lines.append(f"      photo {photo.filename}{caption}")
    return "\n".join(lines) + "\n"
