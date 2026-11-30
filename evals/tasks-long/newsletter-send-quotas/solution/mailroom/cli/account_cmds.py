"""mailroom account ..., key ..., usage"""

from mailroom.api.views import account_view
from mailroom.cli.output import account_id, emit_json, say
from mailroom.errors import Invalid
from mailroom.plans import describe


def register(commands) -> None:
    account = commands.add_parser("account", help="accounts and their plans")
    sub = account.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--plan", default="free")
    add.add_argument("--email", default="")
    add.set_defaults(handler=add_account)

    sub.add_parser("list").set_defaults(handler=list_accounts)

    show = sub.add_parser("show")
    show.add_argument("id", nargs="?")
    show.set_defaults(handler=show_account)

    plan = sub.add_parser("plan", help="move the account to another plan")
    plan.add_argument("plan")
    plan.set_defaults(handler=change_plan)

    limit = sub.add_parser("limit", help="override one of the plan's limits for the account")
    limit.add_argument("name", help="subscribers, messages or api_per_minute")
    limit.add_argument("value", help="a whole number, or 'plan' for the plan's own")
    limit.set_defaults(handler=set_limit)

    commands.add_parser("usage", help="what the account has used of its limits").set_defaults(
        handler=show_usage
    )

    key = commands.add_parser("key", help="API keys")
    ksub = key.add_subparsers(dest="action", required=True)
    kadd = ksub.add_parser("add")
    kadd.add_argument("--label", default="")
    kadd.set_defaults(handler=add_key)
    ksub.add_parser("list").set_defaults(handler=list_keys)
    revoke = ksub.add_parser("revoke")
    revoke.add_argument("id")
    revoke.set_defaults(handler=revoke_key)


def add_account(room, args) -> bool:
    account = room.add_account(args.name, args.plan, args.email)
    if args.json:
        emit_json(account_view(account, room.limits(account.id)))
    else:
        say(f"Added account {account.id} {account.name} ({account.plan})")
    return True


def list_accounts(room, args) -> bool:
    accounts = room.accounts.all()
    if args.json:
        emit_json([account_view(a, room.limits(a.id)) for a in accounts])
        return False
    for account in accounts:
        say(f"{account.id:<5} {account.name:<24} {account.plan}")
    return False


def show_account(room, args) -> bool:
    account = room.account(args.id or account_id(room, args))
    limits = room.limits(account.id)
    if args.json:
        emit_json(account_view(account, limits))
        return False
    say(
        f"{account.name}  [{account.id}]",
        f"  plan            {account.plan}",
        f"  subscribers     {describe(limits['subscribers'])}",
        f"  messages/month  {describe(limits['messages'])}",
        f"  api/minute      {describe(limits['api_per_minute'])}",
    )
    return False


def change_plan(room, args) -> bool:
    account = room.change_plan(account_id(room, args), args.plan)
    say(f"{account.id} is now on the {account.plan} plan")
    return True


def set_limit(room, args) -> bool:
    if args.value == "plan":
        value = None
    else:
        try:
            value = int(args.value)
        except ValueError:
            raise Invalid(f"{args.value!r} is not a whole number or 'plan'.") from None
    account = room.set_limit(account_id(room, args), args.name, value)
    shown = describe(room.limits(account.id)[args.name])
    say(f"{account.id}: {args.name} limit is {shown}")
    return True


def show_usage(room, args) -> bool:
    usage = room.usage(account_id(room, args))
    if args.json:
        emit_json(usage)
        return False
    say(
        f"period          {usage['period']}",
        f"subscribers     {usage['subscribers']['used']:,} of "
        f"{describe(usage['subscribers']['allowed'])}",
        f"messages        {usage['messages']['used']:,} of {describe(usage['messages']['allowed'])}",
        f"api per minute  {describe(usage['api_per_minute']['allowed'])}",
    )
    return False


def add_key(room, args) -> bool:
    key = room.add_key(account_id(room, args), args.label)
    say(f"Added key {key.id}: {key.token}")
    return True


def list_keys(room, args) -> bool:
    for key in room.accounts.keys(account_id(room, args)):
        state = "revoked" if key.revoked else "active"
        say(f"{key.id:<5} {state:<8} {key.token[:10]}...  {key.label}".rstrip())
    return False


def revoke_key(room, args) -> bool:
    key = room.revoke_key(args.id)
    say(f"Revoked {key.id}")
    return True
