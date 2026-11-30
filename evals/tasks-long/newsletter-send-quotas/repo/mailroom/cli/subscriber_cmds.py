"""mailroom sub ..., subs, unsub, resub, confirm, tag, untag, form."""

import re

from mailroom import forms
from mailroom.api.views import subscriber_view
from mailroom.cli.output import (
    emit_json,
    parse_fields,
    say,
    subscriber_card,
    subscriber_line,
)
from mailroom.errors import Invalid

_ID = re.compile(r"^s\d+$")


def register(commands) -> None:
    sub = commands.add_parser("sub", help="one subscriber")
    ssub = sub.add_subparsers(dest="action", required=True)

    add = ssub.add_parser("add")
    add.add_argument("list")
    add.add_argument("email")
    add.add_argument("--name", default="")
    add.add_argument("--tag", action="append", default=[])
    add.add_argument("--field", action="append", default=[], help="name=value")
    add.add_argument("--confirmed", action="store_true", help="skip double opt-in")
    add.set_defaults(handler=add_subscriber)

    show = ssub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_subscriber)

    edit = ssub.add_parser("edit")
    edit.add_argument("id")
    edit.add_argument("--name")
    edit.add_argument("--field", action="append", default=[], help="name=value")
    edit.set_defaults(handler=edit_subscriber)

    delete = ssub.add_parser("delete", help="forget a subscriber completely")
    delete.add_argument("id")
    delete.set_defaults(handler=delete_subscriber)

    subs = commands.add_parser("subs", help="the subscribers of a list")
    subs.add_argument("list")
    subs.add_argument("--status")
    subs.set_defaults(handler=list_subscribers)

    for name, handler, text in (
        ("unsub", unsubscribe, "unsubscribe someone"),
        ("resub", resubscribe, "bring back someone who unsubscribed"),
        ("confirm", confirm, "confirm a pending subscriber (by id or link token)"),
    ):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("id")
        parser.set_defaults(handler=handler)

    for name, handler in (("tag", tag), ("untag", untag)):
        parser = commands.add_parser(name, help=f"{name} a subscriber")
        parser.add_argument("id")
        parser.add_argument("tags", nargs="+")
        parser.set_defaults(handler=handler)

    form = commands.add_parser("form", help="submit the signup form, as a visitor would")
    form.add_argument("list")
    form.add_argument("email")
    form.add_argument("--name", default="")
    form.set_defaults(handler=submit_form)


def show(room, args, subscriber) -> None:
    if args.json:
        emit_json(subscriber_view(subscriber))
    else:
        say(subscriber_line(subscriber))


def add_subscriber(room, args) -> bool:
    subscriber = room.subscribe(
        args.list,
        args.email,
        name=args.name,
        tags=args.tag,
        fields=parse_fields(args.field),
        source="cli",
        confirmed=args.confirmed,
    )
    if args.json:
        emit_json(subscriber_view(subscriber))
    else:
        say(f"Added {subscriber.id} {subscriber.email} ({subscriber.status})")
    return True


def show_subscriber(room, args) -> bool:
    subscriber = room.subscriber(args.id)
    if args.json:
        emit_json(subscriber_view(subscriber))
    else:
        say(*subscriber_card(subscriber, room.mailing_list(subscriber.list_id).name))
    return False


def edit_subscriber(room, args) -> bool:
    fields = parse_fields(args.field) if args.field else None
    show(room, args, room.update_subscriber(args.id, name=args.name, fields=fields))
    return True


def delete_subscriber(room, args) -> bool:
    subscriber = room.delete_subscriber(args.id)
    say(f"Deleted {subscriber.id} {subscriber.email}")
    return True


def list_subscribers(room, args) -> bool:
    subscribers = room.subscribers_of(args.list, args.status)
    if args.json:
        emit_json([subscriber_view(s) for s in subscribers])
        return False
    for subscriber in subscribers:
        say(subscriber_line(subscriber))
    return False


def unsubscribe(room, args) -> bool:
    show(room, args, room.unsubscribe(args.id))
    return True


def resubscribe(room, args) -> bool:
    show(room, args, room.resubscribe(args.id))
    return True


def confirm(room, args) -> bool:
    if _ID.match(args.id):
        subscriber = room.confirm(args.id)
    else:
        subscriber = room.confirm_link(args.id)
    show(room, args, subscriber)
    return True


def tag(room, args) -> bool:
    show(room, args, room.tag(args.id, *args.tags))
    return True


def untag(room, args) -> bool:
    show(room, args, room.untag(args.id, *args.tags))
    return True


def submit_form(room, args) -> bool:
    result = forms.submit(room, args.list, {"email": args.email, "name": args.name})
    if not result.ok:
        raise Invalid(result.message)
    if args.json:
        emit_json(result.to_dict())
    else:
        say(result.message)
    return True
