"""Formatting for the command line, and the small helpers every command module shares."""

import json
import os
import sys

from mailroom.errors import Invalid
from mailroom.models import Campaign, MailingList, Message, Subscriber


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))


def account_id(room, args) -> str:
    """--account, else $MAILROOM_ACCOUNT, else the first account in the file."""
    chosen = getattr(args, "account", None) or os.environ.get("MAILROOM_ACCOUNT")
    if chosen:
        room.accounts.get(chosen)
        return chosen
    return room.accounts.default_id()


def parse_fields(pairs: list[str]) -> dict:
    fields = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name.strip():
            raise Invalid(f"{pair!r} is not name=value.")
        fields[name.strip()] = value
    return fields


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def list_line(mailing_list: MailingList, counts: dict[str, int]) -> str:
    active = counts.get("active", 0)
    pending = counts.get("pending", 0)
    flags = "  double opt-in" if mailing_list.double_opt_in else ""
    return f"{mailing_list.id:<5} {mailing_list.name:<24} {active} active, {pending} pending{flags}"


def subscriber_line(subscriber: Subscriber) -> str:
    name = f"  {subscriber.name}" if subscriber.name else ""
    return f"{subscriber.id:<6} {subscriber.status:<12} {subscriber.email}{name}"


def subscriber_card(subscriber: Subscriber, list_name: str) -> list[str]:
    lines = [f"{subscriber.email}  [{subscriber.id}]"]
    if subscriber.name:
        lines.append(f"  name     {subscriber.name}")
    lines.append(f"  list     {list_name} ({subscriber.list_id})")
    lines.append(f"  status   {subscriber.status}")
    lines.append(f"  source   {subscriber.source}")
    lines.append(f"  joined   {subscriber.created_at}")
    if subscriber.tags:
        lines.append(f"  tags     {', '.join(subscriber.tags)}")
    for name, value in sorted(subscriber.fields.items()):
        lines.append(f"  {name}: {value}")
    return lines


def campaign_line(campaign: Campaign) -> str:
    when = campaign.sent_at or campaign.scheduled_at or ""
    return f"{campaign.id:<5} {campaign.status:<10} {when:<20} {campaign.subject}".rstrip()


def campaign_card(campaign: Campaign) -> list[str]:
    lines = [f"{campaign.subject}  [{campaign.id}]", f"  list      {campaign.list_id}"]
    if campaign.segment_id:
        lines.append(f"  segment   {campaign.segment_id}")
    lines.append(f"  status    {campaign.status}")
    if campaign.scheduled_at:
        lines.append(f"  scheduled {campaign.scheduled_at}")
    if campaign.sent_at:
        lines.append(
            f"  sent      {campaign.sent_at} to {plural(len(campaign.recipients), 'subscriber')}"
        )
    return lines


def message_line(message: Message) -> str:
    return f"{message.id:<6} {message.kind:<13} {message.status:<9} {message.to}  {message.subject}"
