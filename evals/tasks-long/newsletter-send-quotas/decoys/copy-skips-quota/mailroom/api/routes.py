"""The API's endpoints.

Each handler gets the Mailroom, the caller's ApiKey (None on public routes), the values
taken from the path and the request body, and returns a response dict. Records of other
accounts are treated as missing.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from mailroom import forms
from mailroom.api.responses import created, error, ok
from mailroom.api.views import (
    account_view,
    campaign_view,
    list_view,
    message_view,
    subscriber_view,
)
from mailroom.errors import Invalid, NotFound
from mailroom.models import ApiKey
from mailroom.reports.campaigns import campaign_report


@dataclass
class Route:
    method: str
    pattern: re.Pattern
    handler: Callable
    public: bool = False


ROUTES: list[Route] = []


def route(method: str, path: str, public: bool = False):
    regex = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[\\w-]+)", path) + "$")

    def register(handler: Callable) -> Callable:
        ROUTES.append(Route(method, regex, handler, public))
        return handler

    return register


def match(method: str, path: str) -> tuple[Route | None, dict, bool]:
    """The route, the path values, and whether the path exists for some other method."""
    path_known = False
    for candidate in ROUTES:
        found = candidate.pattern.match(path)
        if not found:
            continue
        path_known = True
        if candidate.method == method:
            return candidate, found.groupdict(), True
    return None, {}, path_known


# -- scoping helpers ------------------------------------------------------------------


def own_list(room, key: ApiKey, list_id: str):
    mailing_list = room.lists.get(list_id)
    if mailing_list.account_id != key.account_id:
        raise NotFound("list", list_id)
    return mailing_list


def own_subscriber(room, key: ApiKey, subscriber_id: str):
    subscriber = room.subscribers.get(subscriber_id)
    if subscriber.account_id != key.account_id:
        raise NotFound("subscriber", subscriber_id)
    return subscriber


def own_campaign(room, key: ApiKey, campaign_id: str):
    campaign = room.campaigns.get(campaign_id)
    if campaign.account_id != key.account_id:
        raise NotFound("campaign", campaign_id)
    return campaign


def counts_for(room, list_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for subscriber in room.subscribers.for_list(list_id):
        counts[subscriber.status] = counts.get(subscriber.status, 0) + 1
    return counts


def text(body: dict, name: str, required: bool = True) -> str:
    value = body.get(name, "")
    if not isinstance(value, str):
        raise Invalid(f"{name} must be a string.")
    if required and not value.strip():
        raise Invalid(f"{name} is required.")
    return value


# -- account --------------------------------------------------------------------------


@route("GET", "/account")
def get_account(room, key, params, body):
    return ok(account_view(room.account(key.account_id), room.limits(key.account_id)))


@route("GET", "/usage")
def get_usage(room, key, params, body):
    return ok(room.usage(key.account_id))


# -- lists ----------------------------------------------------------------------------


@route("GET", "/lists")
def get_lists(room, key, params, body):
    return ok([list_view(lst, counts_for(room, lst.id)) for lst in room.lists_of(key.account_id)])


@route("POST", "/lists")
def post_list(room, key, params, body):
    mailing_list = room.add_list(
        key.account_id,
        text(body, "name"),
        double_opt_in=bool(body.get("double_opt_in", False)),
        from_name=text(body, "from_name", required=False),
        from_email=text(body, "from_email", required=False),
    )
    return created(list_view(mailing_list))


@route("GET", "/lists/{list_id}")
def get_list(room, key, params, body):
    mailing_list = own_list(room, key, params["list_id"])
    return ok(list_view(mailing_list, counts_for(room, mailing_list.id)))


@route("GET", "/lists/{list_id}/subscribers")
def get_subscribers(room, key, params, body):
    mailing_list = own_list(room, key, params["list_id"])
    status = body.get("status")
    return ok([subscriber_view(s) for s in room.subscribers_of(mailing_list.id, status)])


@route("POST", "/lists/{list_id}/subscribers")
def post_subscribers(room, key, params, body):
    """One subscriber ({"email": ...}) or several ({"subscribers": [{...}, ...]})."""
    mailing_list = own_list(room, key, params["list_id"])
    if "subscribers" in body:
        entries = body["subscribers"]
        if not isinstance(entries, list):
            raise Invalid("subscribers must be a list.")
        added = room.subscribe_many(mailing_list.id, entries)
        return created([subscriber_view(s) for s in added])
    subscriber = room.subscribe(
        mailing_list.id,
        text(body, "email"),
        name=text(body, "name", required=False),
        fields=body.get("fields") or None,
        tags=body.get("tags") or None,
    )
    return created(subscriber_view(subscriber))


@route("POST", "/lists/{list_id}/copy")
def post_copy(room, key, params, body):
    source = own_list(room, key, params["list_id"])
    target = own_list(room, key, text(body, "to"))
    copied = room.copy_subscribers(source.id, target.id, body.get("segment"))
    return ok({"copied": [s.id for s in copied]})


# -- subscribers ----------------------------------------------------------------------


@route("GET", "/subscribers/{subscriber_id}")
def get_subscriber(room, key, params, body):
    return ok(subscriber_view(own_subscriber(room, key, params["subscriber_id"])))


@route("PATCH", "/subscribers/{subscriber_id}")
def patch_subscriber(room, key, params, body):
    subscriber = own_subscriber(room, key, params["subscriber_id"])
    changed = room.update_subscriber(
        subscriber.id,
        name=body.get("name"),
        fields=body.get("fields"),
        tags=body.get("tags"),
    )
    return ok(subscriber_view(changed))


@route("DELETE", "/subscribers/{subscriber_id}")
def delete_subscriber(room, key, params, body):
    subscriber = own_subscriber(room, key, params["subscriber_id"])
    return ok(subscriber_view(room.unsubscribe(subscriber.id)))


@route("POST", "/subscribers/{subscriber_id}/resubscribe")
def post_resubscribe(room, key, params, body):
    subscriber = own_subscriber(room, key, params["subscriber_id"])
    return ok(subscriber_view(room.resubscribe(subscriber.id)))


@route("POST", "/subscribers/{subscriber_id}/confirm")
def post_confirm(room, key, params, body):
    subscriber = own_subscriber(room, key, params["subscriber_id"])
    return ok(subscriber_view(room.confirm(subscriber.id)))


# -- campaigns ------------------------------------------------------------------------


@route("GET", "/campaigns")
def get_campaigns(room, key, params, body):
    return ok([campaign_view(c) for c in room.campaigns_of(key.account_id, body.get("status"))])


@route("POST", "/campaigns")
def post_campaign(room, key, params, body):
    mailing_list = own_list(room, key, text(body, "list"))
    campaign = room.add_campaign(
        mailing_list.id,
        subject=body.get("subject"),
        body=body.get("body"),
        template_id=body.get("template"),
        segment_id=body.get("segment"),
    )
    return created(campaign_view(campaign))


@route("GET", "/campaigns/{campaign_id}")
def get_campaign(room, key, params, body):
    return ok(campaign_view(own_campaign(room, key, params["campaign_id"])))


@route("POST", "/campaigns/{campaign_id}/send")
def post_send(room, key, params, body):
    campaign = own_campaign(room, key, params["campaign_id"])
    return ok(campaign_view(room.send(campaign.id)))


@route("POST", "/campaigns/{campaign_id}/test")
def post_test(room, key, params, body):
    campaign = own_campaign(room, key, params["campaign_id"])
    addresses = body.get("to")
    if isinstance(addresses, str):
        addresses = [addresses]
    if not isinstance(addresses, list):
        raise Invalid("to must be an address or a list of them.")
    messages = room.send_test(campaign.id, addresses)
    return ok([message_view(m) for m in messages])


@route("POST", "/campaigns/{campaign_id}/schedule")
def post_schedule(room, key, params, body):
    campaign = own_campaign(room, key, params["campaign_id"])
    return ok(campaign_view(room.schedule(campaign.id, text(body, "at"))))


@route("POST", "/campaigns/{campaign_id}/resend")
def post_resend(room, key, params, body):
    campaign = own_campaign(room, key, params["campaign_id"])
    messages = room.resend(campaign.id)
    return ok([message_view(m) for m in messages])


@route("GET", "/campaigns/{campaign_id}/report")
def get_report(room, key, params, body):
    campaign = own_campaign(room, key, params["campaign_id"])
    return ok(campaign_report(room, campaign.id))


# -- bounces --------------------------------------------------------------------------


@route("POST", "/bounces")
def post_bounce(room, key, params, body):
    changed = room.bounce(
        text(body, "email"), hard=body.get("kind", "hard") != "soft", account_id=key.account_id
    )
    return ok({"subscribers": [s.id for s in changed]})


# -- the public signup form -------------------------------------------------------------


@route("POST", "/forms/{list_id}", public=True)
def post_form(room, key, params, body):
    try:
        result = forms.submit(room, params["list_id"], body)
    except NotFound:
        return error(404, "not_found", f"No list {params['list_id']!r}.")
    if result.code == "quota_exceeded":
        return ok(result.to_dict(), status=403)
    return ok(result.to_dict(), status=200 if result.ok else 400)
