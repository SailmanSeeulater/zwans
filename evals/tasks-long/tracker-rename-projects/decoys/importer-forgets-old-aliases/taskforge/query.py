"""The query language used by `find`, saved filters and `taskforge find`.

A query is words separated by spaces. A word of the form `field:value` is a condition;
any other word is text to look for (every one must match; the last may be the start of a
word). A leading `-` negates a condition or excludes a text word.

    workspace:WEB status:todo,in_progress assignee:sam label:bug priority:>=high
    estimate:<=3 created:>=2026-03-01 milestone:1.0 is:open is:unassigned -label:wontfix
    login timeout

Several values separated by commas mean any of them. `assignee:none` matches issues
nobody is assigned to. Comparisons (`>`, `>=`, `<`, `<=`) work for priority (low <
medium < high < urgent), estimate and the created/updated dates.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from taskforge import workflow
from taskforge.clock import day_of
from taskforge.errors import InvalidValue, QueryError
from taskforge.models import Issue

FIELDS = (
    "workspace",
    "status",
    "assignee",
    "reporter",
    "label",
    "priority",
    "type",
    "milestone",
    "estimate",
    "created",
    "updated",
    "is",
)
COMPARABLE = frozenset({"priority", "estimate", "created", "updated"})
STATES = ("open", "closed", "unassigned")
OPERATORS = (">=", "<=", ">", "<")
_FIELD = re.compile(r"^[A-Za-z_]+$")


@dataclass(frozen=True)
class Term:
    field: str
    op: str  # "=", ">", ">=", "<", "<="
    values: tuple
    negated: bool = False


@dataclass
class Query:
    text: str
    terms: list[Term] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)

    def fields(self) -> set[str]:
        return {term.field for term in self.terms}


def parse(text: str) -> Query:
    query = Query(text=text)
    for token in text.split():
        negated = token.startswith("-") and len(token) > 1
        body = token[1:] if negated else token
        name, sep, rest = body.partition(":")
        if sep and _FIELD.match(name):
            query.terms.append(make_term(name.lower(), rest, negated, token))
        elif negated:
            query.excluded.append(body.lower())
        else:
            query.words.append(token.lower())
    return query


def make_term(name: str, rest: str, negated: bool, token: str) -> Term:
    if name == "project":  # the 2.x name of the field
        name = "workspace"
    if name not in FIELDS:
        raise QueryError(f"Unknown field {name!r} in {token!r}; fields are {', '.join(FIELDS)}.")
    op = "="
    for candidate in OPERATORS:
        if rest.startswith(candidate):
            op, rest = candidate, rest[len(candidate) :]
            break
    if op != "=" and name not in COMPARABLE:
        raise QueryError(f"{name} can't be compared in {token!r}.")
    values = [value for value in rest.split(",") if value]
    if not values:
        raise QueryError(f"{token!r} has no value.")
    if op != "=" and len(values) > 1:
        raise QueryError(f"{token!r} compares with more than one value.")
    try:
        cleaned = tuple(clean_value(name, value) for value in values)
    except InvalidValue as exc:
        raise QueryError(f"{token!r}: {exc}") from None
    return Term(name, op, cleaned, negated)


def clean_value(name: str, value: str):
    if name == "workspace":
        return value.upper()
    if name == "status":
        return workflow.check_status(value)
    if name == "priority":
        return workflow.check_priority(value)
    if name == "type":
        return workflow.check_type(value)
    if name == "label":
        return value.lower()
    if name == "estimate":
        try:
            return int(value)
        except ValueError:
            raise InvalidValue(f"{value!r} is not a number.") from None
    if name in ("created", "updated"):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise InvalidValue(f"{value!r} is not a date (YYYY-MM-DD).") from None
    if name == "is":
        if value.lower() not in STATES:
            raise InvalidValue(f"is: takes {', '.join(STATES)}.")
        return value.lower()
    if name == "assignee" and value.lower() == "none":
        return ""
    return value


def compare(left, op: str, right) -> bool:
    if op == "=":
        return left == right
    if op == ">":
        return left > right
    if op == ">=":
        return left >= right
    if op == "<":
        return left < right
    return left <= right


def matches(term: Term, issue: Issue, milestone_names: dict[str, str]) -> bool:
    result = _matches(term, issue, milestone_names)
    return not result if term.negated else result


def _matches(term: Term, issue: Issue, milestone_names: dict[str, str]) -> bool:
    name, op, values = term.field, term.op, term.values
    if name == "workspace":
        return issue.workspace in values
    if name in ("status", "type", "assignee", "reporter"):
        return getattr(issue, name) in values
    if name == "priority":
        if op == "=":
            return issue.priority in values
        return compare(workflow.rank(issue.priority), op, workflow.rank(values[0]))
    if name == "label":
        return any(label in issue.labels for label in values)
    if name == "milestone":
        if issue.milestone_id is None:
            return False
        own = milestone_names.get(issue.milestone_id, "").casefold()
        return any(v == issue.milestone_id or v.casefold() == own for v in values)
    if name == "estimate":
        if issue.estimate is None:
            return False
        return any(compare(issue.estimate, op, value) for value in values)
    if name in ("created", "updated"):
        stamp = issue.created_at if name == "created" else issue.updated_at
        if not stamp:
            return False
        return any(compare(day_of(stamp), op, value) for value in values)
    if name == "is":
        states = {"open": issue.open, "closed": not issue.open, "unassigned": not issue.assignee}
        return any(states[value] for value in values)
    raise QueryError(f"Unknown field {name!r}.")
