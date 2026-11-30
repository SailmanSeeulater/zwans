"""The `mailroom` command.

Every command opens the data file, does its work, and saves the file if it changed
anything. Errors print as "error: ..." on stderr with exit code 1 (argparse's own usage
errors exit 2).
"""

import argparse
import os
import sys
from pathlib import Path

from mailroom import __version__
from mailroom.cli import (
    account_cmds,
    campaign_cmds,
    data_cmds,
    list_cmds,
    report_cmds,
    subscriber_cmds,
)
from mailroom.clock import clock_from_env
from mailroom.errors import MailroomError
from mailroom.room import Mailroom

MODULES = (account_cmds, list_cmds, subscriber_cmds, campaign_cmds, data_cmds, report_cmds)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mailroom", description="Newsletters for small teams.")
    parser.add_argument(
        "--db", type=Path, help="the data file (default: $MAILROOM_DB or ./mailroom.json)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON where it applies")
    parser.add_argument(
        "--account", help="the account to work on (default: $MAILROOM_ACCOUNT or the first)"
    )
    parser.add_argument("--version", action="version", version=f"mailroom {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.db or Path(os.environ.get("MAILROOM_DB", "mailroom.json"))
    try:
        room = Mailroom.open(path, clock=clock_from_env())
        changed = args.handler(room, args)
        if changed:
            room.save()
    except MailroomError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
