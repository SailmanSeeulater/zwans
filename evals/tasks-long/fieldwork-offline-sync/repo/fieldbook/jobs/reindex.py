"""Checking the in-memory indexes against a fresh build (`fieldbook check`)."""

from fieldbook.index import OpenFindingsIndex, SearchIndex


def index_problems(fb) -> list[str]:
    problems = []
    fresh_search = SearchIndex(fb.store)
    fresh_search.rebuild()
    if fresh_search.snapshot() != fb.search_index.snapshot():
        problems.append("The search index is out of date.")
    fresh_findings = OpenFindingsIndex(fb.store)
    fresh_findings.rebuild()
    if fresh_findings.snapshot() != fb.findings_index.snapshot():
        problems.append("The open findings index is out of date.")
    return problems
