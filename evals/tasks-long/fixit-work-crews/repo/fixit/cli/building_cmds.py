"""fixit building / unit / resident / vendor ..."""

from fixit.cli.output import emit_json, say
from fixit.models import CATEGORIES


def register(commands) -> None:
    building = commands.add_parser("building", help="buildings")
    sub = building.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--address", default="")
    add.add_argument("--manager", default="")
    add.set_defaults(handler=add_building)
    listing = sub.add_parser("list")
    listing.set_defaults(handler=list_buildings)
    rename = sub.add_parser("update")
    rename.add_argument("id")
    rename.add_argument("--name")
    rename.add_argument("--address")
    rename.add_argument("--manager")
    rename.set_defaults(handler=update_building)

    unit = commands.add_parser("unit", help="units in a building")
    sub = unit.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("building")
    add.add_argument("label")
    add.add_argument("--floor", type=int)
    add.set_defaults(handler=add_unit)
    listing = sub.add_parser("list")
    listing.add_argument("building", nargs="?")
    listing.set_defaults(handler=list_units)

    resident = commands.add_parser("resident", help="residents")
    sub = resident.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("unit")
    add.add_argument("name")
    add.add_argument("--email", default="")
    add.add_argument("--phone", default="")
    add.set_defaults(handler=add_resident)

    vendor = commands.add_parser("vendor", help="outside vendors")
    sub = vendor.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--category", action="append", default=[], choices=CATEGORIES)
    add.add_argument("--email", default="")
    add.set_defaults(handler=add_vendor)


def add_building(fx, args) -> bool:
    building = fx.add_building(args.name, args.address, args.manager)
    say(f"Added {building.id} {building.name}")
    return True


def list_buildings(fx, args) -> bool:
    buildings = fx.list_buildings()
    if args.json:
        emit_json([building.to_row() for building in buildings])
    else:
        say(*(f"{b.id:<5} {b.name:<24} {b.address}".rstrip() for b in buildings))
    return False


def update_building(fx, args) -> bool:
    building = fx.update_building(
        args.id, name=args.name, address=args.address, manager=args.manager
    )
    say(f"Updated {building.id} {building.name}")
    return True


def add_unit(fx, args) -> bool:
    unit = fx.add_unit(args.building, args.label, args.floor)
    say(f"Added {unit.id} {unit.label}")
    return True


def list_units(fx, args) -> bool:
    units = fx.units(args.building)
    if args.json:
        emit_json([unit.to_row() for unit in units])
    else:
        say(*(f"{u.id:<5} {u.building_id:<5} {u.label}" for u in units))
    return False


def add_resident(fx, args) -> bool:
    resident = fx.add_resident(args.unit, args.name, args.email, args.phone)
    say(f"Added {resident.id} {resident.name}")
    return True


def add_vendor(fx, args) -> bool:
    vendor = fx.add_vendor(args.name, args.category, args.email)
    say(f"Added {vendor.id} {vendor.name}")
    return True
