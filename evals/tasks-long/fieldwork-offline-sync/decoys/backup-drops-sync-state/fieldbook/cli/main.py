"""The command line: `python -m fieldbook ...`.

Every command opens the data file, does its work through `Fieldbook` and, if it changed
anything, saves. Errors fieldbook raises on purpose print "error: ..." and exit 1; usage
errors exit 2, as argparse does.
"""

import argparse
import os
import sys

from fieldbook import Fieldbook
from fieldbook.cli import (
    asset_cmds,
    data_cmds,
    finding_cmds,
    inspection_cmds,
    report_cmds,
    site_cmds,
    template_cmds,
)
from fieldbook.cli.args import data_path
from fieldbook.clock import clock_from_env
from fieldbook.errors import FieldbookError

MODULES = (
    site_cmds,
    asset_cmds,
    template_cmds,
    inspection_cmds,
    finding_cmds,
    report_cmds,
    data_cmds,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fieldbook", description="Site inspections.")
    parser.add_argument("--db", help="the data file (default $FIELDBOOK_DB or ./fieldbook.json)")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument(
        "--replica", help="the replica id for a new or old file (default $FIELDBOOK_REPLICA)"
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def replica_of(args: argparse.Namespace) -> str | None:
    return args.replica or os.environ.get("FIELDBOOK_REPLICA") or None


def open_book(args: argparse.Namespace) -> Fieldbook:
    return Fieldbook.open(data_path(args), clock=clock_from_env(), replica=replica_of(args))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if getattr(args, "standalone", False):
            return args.run(args)
        fb = open_book(args)
        code = args.run(fb, args)
        if getattr(args, "writes", False):
            fb.save()
        return code
    except FieldbookError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
