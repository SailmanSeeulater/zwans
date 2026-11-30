"""Turning a notice into the message file `shelfwise deliver` drops in the outbox folder.

Each message is a small RFC 822-style text file named after the notice ("n12.txt"):

    To: Ada Lovelace <ada@example.org>
    Subject: Ready for pickup: Middlemarch
    Date: 2026-03-02

    Hello Ada Lovelace,
    ...

The header names are part of the format, not text for people, and stay as they are.
"""

from pathlib import Path

from shelfwise.models import Member, Notice


def message_text(notice: Notice, member: Member) -> str:
    to = f"{member.name} <{member.email}>" if member.email else member.name
    headers = [f"To: {to}", f"Subject: {notice.subject}", f"Date: {notice.created_on}"]
    return "\n".join(headers) + "\n\n" + notice.body + "\n"


def write_message(folder: Path, notice: Notice, member: Member) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{notice.id}.txt"
    target.write_text(message_text(notice, member), encoding="utf-8")
    return target
