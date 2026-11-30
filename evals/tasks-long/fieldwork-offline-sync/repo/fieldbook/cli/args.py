"""Argument types shared by the commands: record ids, dates, key=value answers."""

import argparse
import os
import re
from pathlib import Path

from fieldbook import ids
from fieldbook.clock import check_date
from fieldbook.errors import ValidationError


def data_path(args: argparse.Namespace) -> Path:
    """The data file: --db, else $FIELDBOOK_DB, else ./fieldbook.json."""
    return Path(args.db or os.environ.get("FIELDBOOK_DB") or "fieldbook.json")


def id_of(table: str):
    """An argparse type accepting only ids of `table` ("s3" for sites)."""

    def parse(text: str) -> str:
        try:
            return ids.check(text, table)
        except ValidationError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from None

    parse.__name__ = f"{ids.KINDS[table]} id"
    return parse


site_id = id_of("sites")
asset_id = id_of("assets")
template_id = id_of("templates")
inspection_id = id_of("inspections")
finding_id = id_of("findings")
photo_id = id_of("photos")
inspector_id = id_of("inspectors")


_ANY = re.compile(r"^([a-z]+)\d+$")
_TABLES = {prefix: table for table, prefix in ids.PREFIXES.items()}


def any_id(text: str) -> str:
    """An id of any table; which table is told by its prefix."""
    match = _ANY.match(text.strip())
    table = _TABLES.get(match.group(1)) if match else None
    if table is None:
        raise argparse.ArgumentTypeError(f"{text!r} is not a record id")
    return text.strip()


def day(text: str) -> str:
    try:
        return check_date(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def answer(text: str) -> tuple[str, str]:
    key, sep, value = text.partition("=")
    if not sep or not key.strip():
        raise argparse.ArgumentTypeError(f"An answer is KEY=VALUE, not {text!r}")
    return key.strip(), value.strip()
