"""mailroom template ..., campaign ..., campaigns, responder ..."""

from mailroom.api.views import campaign_view, message_view
from mailroom.cli.output import (
    account_id,
    campaign_card,
    campaign_line,
    emit_json,
    plural,
    say,
)


def register(commands) -> None:
    template = commands.add_parser("template", help="templates")
    tsub = template.add_subparsers(dest="action", required=True)
    tadd = tsub.add_parser("add")
    tadd.add_argument("name")
    tadd.add_argument("--subject", required=True)
    tadd.add_argument("--body", default="")
    tadd.set_defaults(handler=add_template)
    preview = tsub.add_parser("preview")
    preview.add_argument("id")
    preview.set_defaults(handler=preview_template)

    campaign = commands.add_parser("campaign", help="campaigns")
    csub = campaign.add_subparsers(dest="action", required=True)

    add = csub.add_parser("add")
    add.add_argument("list")
    add.add_argument("--subject")
    add.add_argument("--body")
    add.add_argument("--template")
    add.add_argument("--segment")
    add.set_defaults(handler=add_campaign)

    for name, handler in (
        ("show", show_campaign),
        ("send", send_campaign),
        ("unschedule", unschedule_campaign),
        ("cancel", cancel_campaign),
        ("resend", resend_campaign),
        ("audience", show_audience),
    ):
        parser = csub.add_parser(name)
        parser.add_argument("id")
        parser.set_defaults(handler=handler)

    test = csub.add_parser("test", help="send the campaign to a few addresses to check it")
    test.add_argument("id")
    test.add_argument("addresses", nargs="+")
    test.set_defaults(handler=test_campaign)

    schedule = csub.add_parser("schedule")
    schedule.add_argument("id")
    schedule.add_argument("at")
    schedule.set_defaults(handler=schedule_campaign)

    campaigns = commands.add_parser("campaigns", help="the account's campaigns")
    campaigns.add_argument("--status")
    campaigns.set_defaults(handler=list_campaigns)

    responder = commands.add_parser("responder", help="autoresponders")
    rsub = responder.add_subparsers(dest="action", required=True)
    radd = rsub.add_parser("add")
    radd.add_argument("list")
    radd.add_argument("template")
    radd.add_argument("--delay", type=int, default=0, help="minutes after joining")
    radd.set_defaults(handler=add_responder)
    for name, active in (("on", True), ("off", False)):
        parser = rsub.add_parser(name)
        parser.add_argument("id")
        parser.set_defaults(handler=switch_responder, active=active)


def show(args, campaign) -> None:
    if args.json:
        emit_json(campaign_view(campaign))
    else:
        say(*campaign_card(campaign))


def add_template(room, args) -> bool:
    template = room.add_template(account_id(room, args), args.name, args.subject, args.body)
    say(f"Added template {template.id} {template.name}")
    return True


def preview_template(room, args) -> bool:
    subject, body = room.templates.preview(args.id)
    say(f"Subject: {subject}", "", body)
    return False


def add_campaign(room, args) -> bool:
    campaign = room.add_campaign(
        args.list,
        subject=args.subject,
        body=args.body,
        template_id=args.template,
        segment_id=args.segment,
    )
    if args.json:
        emit_json(campaign_view(campaign))
    else:
        say(f"Added campaign {campaign.id}")
    return True


def show_campaign(room, args) -> bool:
    show(args, room.campaign(args.id))
    return False


def send_campaign(room, args) -> bool:
    campaign = room.send(args.id)
    if args.json:
        emit_json(campaign_view(campaign))
    else:
        say(f"Sent {campaign.id} to {plural(len(campaign.recipients), 'subscriber')}")
    return True


def test_campaign(room, args) -> bool:
    messages = room.send_test(args.id, args.addresses)
    if args.json:
        emit_json([message_view(m) for m in messages])
    else:
        say(f"Sent {plural(len(messages), 'test message')}")
    return True


def schedule_campaign(room, args) -> bool:
    campaign = room.schedule(args.id, args.at)
    say(f"Scheduled {campaign.id} for {campaign.scheduled_at}")
    return True


def unschedule_campaign(room, args) -> bool:
    show(args, room.unschedule(args.id))
    return True


def cancel_campaign(room, args) -> bool:
    show(args, room.cancel(args.id))
    return True


def resend_campaign(room, args) -> bool:
    messages = room.resend(args.id)
    if args.json:
        emit_json([message_view(m) for m in messages])
    else:
        say(f"Sent {args.id} to {plural(len(messages), 'new subscriber')}")
    return True


def show_audience(room, args) -> bool:
    audience = room.audience(args.id)
    if args.json:
        emit_json([s.id for s in audience])
    else:
        say(f"{plural(len(audience), 'subscriber')}")
        for subscriber in audience:
            say(f"  {subscriber.id:<6} {subscriber.email}")
    return False


def list_campaigns(room, args) -> bool:
    campaigns = room.campaigns_of(account_id(room, args), args.status)
    if args.json:
        emit_json([campaign_view(c) for c in campaigns])
        return False
    for campaign in campaigns:
        say(campaign_line(campaign))
    return False


def add_responder(room, args) -> bool:
    responder = room.add_autoresponder(args.list, args.template, args.delay)
    say(f"Added autoresponder {responder.id}")
    return True


def switch_responder(room, args) -> bool:
    with room.operation("switch autoresponder"):
        responder = room.autoresponders.set_active(args.id, args.active)
    say(f"{responder.id} is {'on' if responder.active else 'off'}")
    return True
