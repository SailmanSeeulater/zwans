"""The `taskforge` command.

Every command opens the data file, does its work, and saves the file if it changed
anything. Errors print as "error: ..." on stderr with exit code 1.
"""

import argparse
import os
import sys
from pathlib import Path

from taskforge import __version__
from taskforge.cli import (
    data_cmds,
    filter_cmds,
    issue_cmds,
    job_cmds,
    milestone_cmds,
    project_cmds,
    report_cmds,
    webhook_cmds,
)
from taskforge.clock import clock_from_env
from taskforge.errors import TrackerError
from taskforge.tracker import Tracker

MODULES = (
    project_cmds,
    issue_cmds,
    milestone_cmds,
    filter_cmds,
    report_cmds,
    data_cmds,
    webhook_cmds,
    job_cmds,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taskforge", description="A small issue tracker: projects, issues, milestones."
    )
    parser.add_argument(
        "--db", type=Path, help="the data file (default: $TASKFORGE_DB or ./taskforge.json)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON where it applies")
    parser.add_argument("--version", action="version", version=f"taskforge {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.db or Path(os.environ.get("TASKFORGE_DB", "taskforge.json"))
    try:
        tracker = Tracker.open(path, clock=clock_from_env())
        changed = args.handler(tracker, args)
        if changed:
            tracker.save()
    except TrackerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
