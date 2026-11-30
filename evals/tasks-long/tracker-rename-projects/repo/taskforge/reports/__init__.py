"""Reports. Each has a function that builds a report object (with `to_dict()` for --json)
and a `render_*` function for the text form."""

from taskforge.reports.aging import aging_report, render_aging
from taskforge.reports.burndown import burndown_report, render_burndown
from taskforge.reports.summary import render_summary, summary_report
from taskforge.reports.velocity import render_velocity, velocity_report
from taskforge.reports.workload import render_workload, workload_report

__all__ = [
    "aging_report",
    "burndown_report",
    "render_aging",
    "render_burndown",
    "render_summary",
    "render_velocity",
    "render_workload",
    "summary_report",
    "velocity_report",
    "workload_report",
]
