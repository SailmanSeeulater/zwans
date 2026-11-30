"""The `fixit` command.

Every command opens the data file, does its work, and saves the file if it changed
anything. Errors print as "error: ..." on stderr with exit code 1; usage errors are
argparse's (exit code 2).
"""

import argparse
import os
import sys
from pathlib import Path

from fixit import __version__
from fixit.app import Fixit
from fixit.cli import (
    building_cmds,
    crew_cmds,
    data_cmds,
    job_cmds,
    order_cmds,
    report_cmds,
    tech_cmds,
    visit_cmds,
)
from fixit.clock import clock_from_env
from fixit.errors import FixitError

MODULES = (
    building_cmds,
    tech_cmds,
    order_cmds,
    crew_cmds,
    visit_cmds,
    data_cmds,
    report_cmds,
    job_cmds,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fixit", description="Maintenance work orders.")
    parser.add_argument(
        "--db", type=Path, help="the data file (default: $FIXIT_DB or ./fixit.json)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON where it applies")
    parser.add_argument("--version", action="version", version=f"fixit {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.db or Path(os.environ.get("FIXIT_DB", "fixit.json"))
    try:
        fx = Fixit.open(path, clock=clock_from_env())
        args.path = path
        changed = args.handler(fx, args)
        if changed:
            fx.save()
    except FixitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
