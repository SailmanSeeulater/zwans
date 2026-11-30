"""Delivering notices: each unsent notice becomes a message file in the outbox folder,
which the mail relay picks up, and is marked as sent."""

from pathlib import Path

from shelfwise.notices.outbox import write_message


def deliver(library, folder: Path) -> list[Path]:
    written = []
    today = library.today()
    with library.operation("deliver"):
        for notice in library.notices.all(unsent_only=True):
            member = library.members.get(notice.member_id)
            written.append(write_message(folder, notice, member))
            library.notices.mark_sent(notice, today)
    return written
