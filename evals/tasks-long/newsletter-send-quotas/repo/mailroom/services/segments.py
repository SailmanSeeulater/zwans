"""Segments: the part of a list a campaign goes to.

A segment is a list of rules, all of which (or, with match "any", any of which) a
subscriber must meet:

    tag=vip            has the tag          tag!=vip       doesn't have it
    field:city=Berlin  field equals         field:city!=   field is empty
    email~@gmail.com   address contains     source=form    came from the signup form
    joined>=2026-01-01 joined on or after   joined<2026-01-01

Comparisons of text ignore case.
"""

import re

from mailroom import ids
from mailroom.errors import Invalid, NotFound
from mailroom.models import Segment, Subscriber
from mailroom.services.base import Service

_RULE = re.compile(r"^(tag|field:[a-z_][a-z0-9_]*|email|source|joined)(=|!=|~|>=|<)(.*)$")


def parse_rule(text: str) -> tuple[str, str, str]:
    match = _RULE.match(text.strip())
    if not match:
        raise Invalid(f"{text!r} is not a segment rule (like tag=vip or field:city=Berlin).")
    subject, operator, value = match.groups()
    if subject == "joined" and operator not in (">=", "<"):
        raise Invalid("joined takes >= or <.")
    if subject != "joined" and operator in (">=", "<"):
        raise Invalid(f"{subject} can't be compared with {operator}.")
    return subject, operator, value.strip()


def meets(subscriber: Subscriber, rule: str) -> bool:
    subject, operator, value = parse_rule(rule)
    wanted = value.lower()
    if subject == "tag":
        has = wanted in subscriber.tags
        return has if operator == "=" else not has
    if subject == "joined":
        joined = subscriber.created_at[:10]
        return joined >= value if operator == ">=" else joined < value
    if subject == "email":
        actual = subscriber.email.lower()
    elif subject == "source":
        actual = subscriber.source.lower()
    else:
        actual = str(subscriber.fields.get(subject.partition(":")[2], "")).lower()
    if operator == "~":
        return wanted in actual
    if operator == "=":
        return actual == wanted
    return actual != wanted


def matches(subscriber: Subscriber, segment: Segment) -> bool:
    results = [meets(subscriber, rule) for rule in segment.rules]
    if not results:
        return True
    return all(results) if segment.match == "all" else any(results)


class SegmentService(Service):
    def __init__(self, *args, lists) -> None:
        super().__init__(*args)
        self.lists = lists

    def create(self, list_id: str, name: str, rules: list[str], match: str = "all") -> Segment:
        mailing_list = self.lists.get(list_id)
        if match not in ("all", "any"):
            raise Invalid("match is 'all' or 'any'.")
        for rule in rules:
            parse_rule(rule)
        segment = Segment(
            id=ids.next_id(self.store, "segments"),
            account_id=mailing_list.account_id,
            list_id=list_id,
            name=name.strip() or "segment",
            rules=[rule.strip() for rule in rules],
            match=match,
        )
        self.store.put("segments", segment.to_row())
        return segment

    def get(self, segment_id: str) -> Segment:
        row = self.store.get("segments", segment_id)
        if row is None:
            raise NotFound("segment", segment_id)
        return Segment.from_row(row)

    def for_list(self, list_id: str) -> list[Segment]:
        return [Segment.from_row(row) for row in self.store.find("segments", list_id=list_id)]

    def members(self, segment_id: str) -> list[Subscriber]:
        segment = self.get(segment_id)
        return [
            Subscriber.from_row(row)
            for row in self.store.find("subscribers", list_id=segment.list_id, status="active")
            if matches(Subscriber.from_row(row), segment)
        ]
