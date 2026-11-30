"""Reports. Each module has a function returning rows (plain dicts) and a `render` text form."""

from fieldbook.reports.findings import open_findings_report
from fieldbook.reports.inspectors import workload_report
from fieldbook.reports.regions import region_report
from fieldbook.reports.sites import site_summary

__all__ = ["open_findings_report", "region_report", "site_summary", "workload_report"]
