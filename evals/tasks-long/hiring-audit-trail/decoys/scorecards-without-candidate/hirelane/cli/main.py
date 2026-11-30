"""The `hirelane` command.

Every command opens the data file, does its work, and saves the file if it changed
anything. Changes are made by `--as NAME`, else $HIRELANE_ACTOR, else "unknown". Errors
print as "error: ..." on stderr with exit code 1.
"""

import argparse
import os
import sys
from pathlib import Path

from hirelane import __version__
from hirelane.cli import (
    application_cmds,
    candidate_cmds,
    data_cmds,
    interview_cmds,
    job_cmds,
    offer_cmds,
    report_cmds,
)
from hirelane.audit import DEFAULT_ACTOR
from hirelane.clock import clock_from_env
from hirelane.errors import HirelaneError
from hirelane.hirelane import Hirelane

MODULES = (
    job_cmds,
    candidate_cmds,
    application_cmds,
    interview_cmds,
    offer_cmds,
    data_cmds,
    report_cmds,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hirelane", description="A small applicant tracker.")
    parser.add_argument(
        "--db", type=Path, help="the data file (default: $HIRELANE_DB or ./hirelane.json)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON where it applies")
    parser.add_argument(
        "--as", dest="actor", metavar="NAME", help="who is acting (default: $HIRELANE_ACTOR)"
    )
    parser.add_argument("--version", action="version", version=f"hirelane {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.db or Path(os.environ.get("HIRELANE_DB", "hirelane.json"))
    actor = args.actor if args.actor is not None else os.environ.get("HIRELANE_ACTOR")
    try:
        hl = Hirelane.open(path, clock=clock_from_env(), actor=DEFAULT_ACTOR)
        if actor is not None:
            hl.actor = actor
        changed = args.handler(hl, args)
        if changed:
            hl.save()
    except HirelaneError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
