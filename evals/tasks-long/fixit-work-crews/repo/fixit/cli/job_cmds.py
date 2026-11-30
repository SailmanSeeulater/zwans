"""fixit jobs ..., fixit notices, fixit webhook ..."""

import urllib.request

from fixit.cli.output import emit_json, say
from fixit.jobs.dispatcher import deliver
from fixit.jobs.escalation import run_escalations
from fixit.jobs.reminders import run_reminders
from fixit.services.webhooks import EVENTS


def register(commands) -> None:
    jobs = commands.add_parser("jobs", help="the scheduled jobs, run by hand")
    sub = jobs.add_subparsers(dest="job", required=True)
    escalate = sub.add_parser("escalate", help="deadline warnings and escalations")
    escalate.add_argument("--now", help="pretend it is this time (ISO, UTC)")
    escalate.set_defaults(handler=escalate_job)
    remind = sub.add_parser("remind", help="reminders for the visits on a day")
    remind.add_argument("day")
    remind.set_defaults(handler=remind_job)
    send = sub.add_parser("deliver", help="send the webhook outbox")
    send.set_defaults(handler=deliver_job)

    notices = commands.add_parser("notices", help="notices sent")
    notices.add_argument("--to")
    notices.add_argument("--kind")
    notices.set_defaults(handler=list_notices)

    webhook = commands.add_parser("webhook", help="webhook subscriptions")
    sub = webhook.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("url")
    add.add_argument("events", help=f"comma-separated, or * ({', '.join(EVENTS)})")
    add.add_argument("--technician")
    add.set_defaults(handler=add_webhook)
    listing = sub.add_parser("list")
    listing.set_defaults(handler=list_webhooks)
    remove = sub.add_parser("remove")
    remove.add_argument("id")
    remove.set_defaults(handler=remove_webhook)


def escalate_job(fx, args) -> bool:
    sent = run_escalations(fx, args.now)
    say(f"Sent {len(sent)} notices")
    return True


def remind_job(fx, args) -> bool:
    sent = run_reminders(fx, args.day)
    say(f"Sent {len(sent)} reminders")
    return True


def _post(url: str, body: bytes, headers: dict[str, str]) -> None:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - http(s) only
        if response.status >= 300:
            raise OSError(f"HTTP {response.status}")


def deliver_job(fx, args) -> bool:
    result = deliver(fx, _post)
    say(f"Sent {result.sent}, retrying {result.retrying}, failed {result.failed}")
    return True


def list_notices(fx, args) -> bool:
    notices = fx.notices(args.to, args.kind)
    if args.json:
        emit_json(
            [
                {"id": n.id, "at": n.at, "to": n.to, "kind": n.kind, "order_id": n.order_id, "text": n.text}
                for n in notices
            ]
        )
    else:
        say(*(f"{n.at}  {n.to:<14} {n.kind:<15} {n.text}" for n in notices))
    return False


def add_webhook(fx, args) -> bool:
    events = [name.strip() for name in args.events.split(",") if name.strip()]
    subscription = fx.subscribe(args.url, events, args.technician)
    say(f"Added {subscription.id} (secret {subscription.secret})")
    return True


def list_webhooks(fx, args) -> bool:
    subscriptions = fx.subscriptions()
    if args.json:
        emit_json([{**s.to_row(), "secret": "…"} for s in subscriptions])
    else:
        say(*(f"{s.id:<5} {s.url}  {','.join(s.events)}  {s.technician_id or ''}" for s in subscriptions))
    return False


def remove_webhook(fx, args) -> bool:
    fx.unsubscribe(args.id)
    return True
