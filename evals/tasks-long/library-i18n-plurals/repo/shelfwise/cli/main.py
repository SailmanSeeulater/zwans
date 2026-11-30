"""The `shelfwise` command.

Every command opens the data file, does its work, and saves the file if it changed
anything. Errors print as "error: ..." on stderr with exit code 1; mistakes in the
command line itself are argparse's (exit code 2).
"""

import argparse
import os
import sys
from pathlib import Path

from shelfwise import __version__
from shelfwise.cli import (
    branch_cmds,
    catalogue_cmds,
    data_cmds,
    hold_cmds,
    job_cmds,
    loan_cmds,
    member_cmds,
    report_cmds,
)
from shelfwise.clock import clock_from_env
from shelfwise.errors import LibraryError
from shelfwise.library import Library

MODULES = (
    branch_cmds,
    catalogue_cmds,
    member_cmds,
    loan_cmds,
    hold_cmds,
    job_cmds,
    report_cmds,
    data_cmds,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shelfwise", description="Lending for a library.")
    parser.add_argument(
        "--db", type=Path, help="the data file (default: $SHELFWISE_DB or ./library.json)"
    )
    parser.add_argument("--json", action="store_true", help="print JSON where it applies")
    parser.add_argument("--version", action="version", version=f"shelfwise {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for module in MODULES:
        module.register(commands)
    return parser


def data_path(args: argparse.Namespace) -> Path:
    return args.db or Path(os.environ.get("SHELFWISE_DB") or "library.json")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = data_path(args)
    try:
        library = Library.open(path, clock=clock_from_env())
        changed = args.handler(library, args)
        if changed:
            library.save()
    except LibraryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
