"""`shelfwise branch ...`, `shelfwise transfers`, `shelfwise receive`, and the library's
own settings (`shelfwise library ...`, `shelfwise policy ...`)."""

from shelfwise.cli.output import emit_json, say
from shelfwise.cli.routing import route_lines


def register(commands) -> None:
    branch = commands.add_parser("branch", help="branches")
    sub = branch.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add", help="add a branch")
    add.add_argument("code")
    add.add_argument("name")
    add.set_defaults(handler=add_branch)
    listing = sub.add_parser("list", help="list the branches")
    listing.set_defaults(handler=list_branches)
    close = sub.add_parser("close", help="close a branch")
    close.add_argument("branch")
    close.set_defaults(handler=close_branch)
    reopen = sub.add_parser("open", help="reopen a closed branch")
    reopen.add_argument("branch")
    reopen.set_defaults(handler=open_branch)

    transfers = commands.add_parser("transfers", help="copies in transit")
    transfers.set_defaults(handler=list_transfers)
    receive = commands.add_parser("receive", help="receive a copy sent from another branch")
    receive.add_argument("barcode")
    receive.add_argument("--branch", required=True)
    receive.set_defaults(handler=receive_copy)

    library = commands.add_parser("library", help="the library's settings")
    lsub = library.add_subparsers(dest="action", required=True)
    rename = lsub.add_parser("rename", help="rename the library")
    rename.add_argument("name")
    rename.set_defaults(handler=rename_library)
    show = lsub.add_parser("show", help="show the library's settings")
    show.set_defaults(handler=show_library)
    language = lsub.add_parser("language", help="set the library's default language")
    language.add_argument("code")
    language.set_defaults(handler=set_language)

    policy = commands.add_parser("policy", help="the lending policy")
    psub = policy.add_subparsers(dest="action", required=True)
    pshow = psub.add_parser("show", help="show the policy")
    pshow.set_defaults(handler=show_policy)
    pset = psub.add_parser("set", help="change one policy value")
    pset.add_argument("name")
    pset.add_argument("value")
    pset.set_defaults(handler=set_policy)


def add_branch(library, args) -> bool:
    branch = library.add_branch(args.code, args.name)
    if args.json:
        emit_json(branch.to_row())
    else:
        say(args.t("branch.added", code=branch.code, name=branch.name))
    return True


def list_branches(library, args) -> bool:
    branches = library.branches.all()
    if args.json:
        emit_json([b.to_row() for b in branches])
        return False
    if not branches:
        say(args.t("branch.none"))
    for branch in branches:
        flag = "" if branch.open else "  " + args.t("branch.closed_flag")
        say(f"{branch.code:<8} {branch.name}{flag}")
    return False


def close_branch(library, args) -> bool:
    branch = library.close_branch(args.branch)
    say(args.t("branch.closed", name=branch.name))
    return True


def open_branch(library, args) -> bool:
    branch = library.open_branch(args.branch)
    say(args.t("branch.reopened", name=branch.name))
    return True


def list_transfers(library, args) -> bool:
    transfers = library.transfers.in_transit()
    if args.json:
        emit_json([t.to_row() for t in transfers])
        return False
    if not transfers:
        say(args.t("transfers.none"))
    for transfer in transfers:
        copy = library.copy(transfer.copy_id)
        source = library.branch(transfer.from_branch)
        target = library.branch(transfer.to_branch)
        say(
            args.t(
                "transfers.line",
                barcode=copy.barcode,
                source=source.code,
                target=target.code,
                date=transfer.sent_on,
            )
        )
    return False


def receive_copy(library, args) -> bool:
    route = library.receive(args.barcode, args.branch)
    branch = library.branch(args.branch)
    if args.json:
        emit_json(route.copy.to_row())
        return True
    say(
        args.t("receive.done", barcode=route.copy.barcode, branch=branch.name),
        *route_lines(library, route, args.t),
    )
    return True


def rename_library(library, args) -> bool:
    library.rename(args.name)
    say(args.t("library.renamed", name=library.name))
    return True


def show_library(library, args) -> bool:
    if args.json:
        emit_json(
            {
                "name": library.name,
                "language": library.default_language,
                "policy": library.policy.to_dict(),
            }
        )
        return False
    say(library.name, args.t("library.language_line", language=library.default_language))
    return False


def set_language(library, args) -> bool:
    language = library.set_default_language(args.code)
    say(args.t("library.language_set", language=language))
    return True


def show_policy(library, args) -> bool:
    policy = library.policy.to_dict()
    if args.json:
        emit_json(policy)
        return False
    for name, value in policy.items():
        say(f"{name} = {value}")
    return False


def set_policy(library, args) -> bool:
    policy = library.set_policy(args.name, args.value)
    say(args.t("policy.set", name=args.name, value=policy.to_dict()[args.name]))
    return True
