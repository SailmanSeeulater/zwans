"""The morning digest: per inspector, what is due today and what is late, and the open
findings past their due date (`fieldbook digest`)."""

from collections import defaultdict

from fieldbook.clock import today


def digest(fb, on: str | None = None) -> str:
    day = on or today(fb.clock)
    names = {inspector.id: inspector.name for inspector in fb.inspectors()}
    by_inspector = defaultdict(list)
    for item in fb.due(on=day):
        by_inspector[item.inspection.inspector_id].append(item)
    lines = [f"Digest for {day}"]
    if not by_inspector:
        lines.append("Nothing due.")
    for inspector_id in sorted(by_inspector, key=lambda key: (key is None, key or "")):
        lines.append("")
        lines.append(names.get(inspector_id, "Not assigned") if inspector_id else "Not assigned")
        for item in by_inspector[inspector_id]:
            late = f" ({item.days_late} days late)" if item.days_late else ""
            lines.append(f"  {item.inspection.id}  {item.site_name}{late}")
    late_findings = [
        finding for finding in fb.findings(status="open") if finding.due and finding.due < day
    ]
    if late_findings:
        lines.append("")
        lines.append("Findings past their due date")
        for finding in late_findings:
            lines.append(f"  {finding.id}  [{finding.severity}] {finding.title} (due {finding.due})")
    return "\n".join(lines) + "\n"
