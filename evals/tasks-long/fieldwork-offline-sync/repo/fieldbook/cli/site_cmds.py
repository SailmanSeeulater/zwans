"""`fieldbook site ...`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import describe, show
from fieldbook.reports.tables import render_table

FIELDS = ["id", "name", "address", "region", "tags", "notes", "open_findings",
          "last_inspected"]


def register(commands) -> None:
    site = commands.add_parser("site", help="sites").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )

    add = site.add_parser("add", help="add a site")
    add.add_argument("name")
    add.add_argument("--address", default="")
    add.add_argument("--region", default="")
    add.add_argument("--tag", action="append", default=[])
    add.add_argument("--notes", default="")
    add.set_defaults(run=add_site, writes=True)

    listing = site.add_parser("list", help="list sites")
    listing.add_argument("--region")
    listing.add_argument("--tag")
    listing.add_argument("--all", action="store_true", help="ignore the home region")
    listing.set_defaults(run=list_sites)

    view = site.add_parser("show", help="show a site")
    view.add_argument("site", type=types.site_id)
    view.set_defaults(run=show_site)

    edit = site.add_parser("edit", help="change a site")
    edit.add_argument("site", type=types.site_id)
    for name in ("name", "address", "region", "notes"):
        edit.add_argument(f"--{name}")
    edit.set_defaults(run=edit_site, writes=True)

    remove = site.add_parser("remove", help="remove a site with everything at it")
    remove.add_argument("site", type=types.site_id)
    remove.set_defaults(run=remove_site, writes=True)


def add_site(fb, args) -> int:
    site = fb.add_site(
        args.name, address=args.address, region=args.region, tags=args.tag, notes=args.notes
    )
    show(args, site, f"Added site {site.id}: {site.name}")
    return 0


def list_sites(fb, args) -> int:
    region = args.region
    if region is None and not args.all:
        region = fb.setting("home_region")
    sites = fb.sites(region=region, tag=args.tag)
    rows = [[s.id, s.name, s.region, ", ".join(s.tags), s.open_findings,
             s.last_inspected or "-"] for s in sites]
    text = render_table(["id", "name", "region", "tags", "open", "last inspected"], rows)
    show(args, sites, text)
    return 0


def show_site(fb, args) -> int:
    site = fb.site(args.site)
    assets = fb.assets(site_id=site.id)
    text = describe(site, FIELDS)
    if assets:
        text += "\nassets: " + ", ".join(f"{a.id} {a.name}" for a in assets)
    show(args, site, text)
    return 0


def edit_site(fb, args) -> int:
    site = fb.update_site(
        args.site, name=args.name, address=args.address, region=args.region, notes=args.notes
    )
    show(args, site, describe(site, FIELDS))
    return 0


def remove_site(fb, args) -> int:
    fb.remove_site(args.site)
    show(args, {"removed": args.site}, f"Removed site {args.site}.")
    return 0
