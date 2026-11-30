"""`fieldbook asset ...`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import describe, show
from fieldbook.reports.tables import render_table

FIELDS = ["id", "site_id", "name", "kind", "serial", "tags"]


def register(commands) -> None:
    asset = commands.add_parser("asset", help="assets").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )

    add = asset.add_parser("add", help="add an asset to a site")
    add.add_argument("site", type=types.site_id)
    add.add_argument("name")
    add.add_argument("--kind", default="")
    add.add_argument("--serial", default="")
    add.add_argument("--tag", action="append", default=[])
    add.set_defaults(run=add_asset, writes=True)

    listing = asset.add_parser("list", help="list assets")
    listing.add_argument("--site", type=types.site_id)
    listing.add_argument("--kind")
    listing.set_defaults(run=list_assets)

    view = asset.add_parser("show", help="show an asset")
    view.add_argument("asset", type=types.asset_id)
    view.set_defaults(run=show_asset)

    edit = asset.add_parser("edit", help="change an asset")
    edit.add_argument("asset", type=types.asset_id)
    for name in ("name", "kind", "serial"):
        edit.add_argument(f"--{name}")
    edit.set_defaults(run=edit_asset, writes=True)

    remove = asset.add_parser("remove", help="remove an asset and its inspections")
    remove.add_argument("asset", type=types.asset_id)
    remove.set_defaults(run=remove_asset, writes=True)


def add_asset(fb, args) -> int:
    asset = fb.add_asset(args.site, args.name, kind=args.kind, serial=args.serial, tags=args.tag)
    show(args, asset, f"Added asset {asset.id}: {asset.name}")
    return 0


def list_assets(fb, args) -> int:
    assets = fb.assets(site_id=args.site, kind=args.kind)
    rows = [[a.id, a.site_id, a.name, a.kind, a.serial, ", ".join(a.tags)] for a in assets]
    show(args, assets, render_table(["id", "site", "name", "kind", "serial", "tags"], rows))
    return 0


def show_asset(fb, args) -> int:
    asset = fb.asset(args.asset)
    inspections = fb.inspections(asset_id=asset.id)
    text = describe(asset, FIELDS)
    if inspections:
        text += "\ninspections: " + ", ".join(f"{i.id} ({i.status})" for i in inspections)
    show(args, asset, text)
    return 0


def edit_asset(fb, args) -> int:
    asset = fb.update_asset(args.asset, name=args.name, kind=args.kind, serial=args.serial)
    show(args, asset, describe(asset, FIELDS))
    return 0


def remove_asset(fb, args) -> int:
    fb.remove_asset(args.asset)
    show(args, {"removed": args.asset}, f"Removed asset {args.asset}.")
    return 0
