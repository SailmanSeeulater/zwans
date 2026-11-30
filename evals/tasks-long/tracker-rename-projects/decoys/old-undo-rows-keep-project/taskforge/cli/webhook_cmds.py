"""taskforge webhook add/list/remove/pause/resume, deliver."""

from taskforge.cli.output import add_workspace_option, emit_json, say
from taskforge.jobs.dispatcher import deliver


def register(commands) -> None:
    webhook = commands.add_parser("webhook", help="webhook subscriptions")
    sub = webhook.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("url")
    add.add_argument("--event", action="append", default=[], help="an event name, or *")
    add_workspace_option(add, "only events of this workspace")
    add.add_argument("--secret")
    add.set_defaults(handler=add_webhook)

    sub.add_parser("list").set_defaults(handler=list_webhooks)

    for name, handler in (
        ("remove", remove_webhook),
        ("pause", pause_webhook),
        ("resume", resume_webhook),
    ):
        parser = sub.add_parser(name)
        parser.add_argument("id")
        parser.set_defaults(handler=handler)

    commands.add_parser("deliver", help="send pending webhook messages").set_defaults(
        handler=do_deliver
    )


def describe(subscription) -> str:
    scope = f"  [workspace {subscription.workspace}]" if subscription.workspace else ""
    paused = "  (paused)" if not subscription.active else ""
    return f"{subscription.id:<5} {subscription.url}  {', '.join(subscription.events)}{scope}{paused}"


def add_webhook(tracker, args) -> bool:
    subscription = tracker.subscribe(
        args.url, args.event or ["*"], workspace=args.workspace, secret=args.secret
    )
    say(f"Added {describe(subscription)}")
    return True


def list_webhooks(tracker, args) -> bool:
    subscriptions = tracker.subscriptions()
    if args.json:
        emit_json([s.to_dict() for s in subscriptions])
    elif subscriptions:
        say(*(describe(s) for s in subscriptions))
    else:
        say("No webhooks.")
    return False


def remove_webhook(tracker, args) -> bool:
    tracker.unsubscribe(args.id)
    say(f"Removed {args.id}")
    return True


def pause_webhook(tracker, args) -> bool:
    with tracker.operation("pause webhook"):
        tracker.webhooks.set_active(args.id, False)
    say(f"Paused {args.id}")
    return True


def resume_webhook(tracker, args) -> bool:
    with tracker.operation("resume webhook"):
        tracker.webhooks.set_active(args.id, True)
    say(f"Resumed {args.id}")
    return True


def do_deliver(tracker, args) -> bool:
    report = deliver(tracker)
    say(report.summary())
    return bool(report.delivered or report.retrying or report.failed)
