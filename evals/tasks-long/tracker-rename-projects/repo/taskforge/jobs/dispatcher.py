"""Delivering the webhook outbox.

Each pending message whose time has come is POSTed as JSON to its subscription's URL:

    {"id": "ob12", "event": "issue.created", "created_at": "...", "data": {...payload...}}

with an `X-Taskforge-Signature` header (HMAC-SHA256 of the body with the subscription's
secret, hex) and an `X-Taskforge-Event` header naming the event. A 2xx answer delivers
it. Anything else, or no answer, is retried later, waiting twice as long each time, until
the attempts run out and the message is marked failed. Messages go out oldest first.

The transport is passed in: `transport(url, body, headers) -> status code`, raising
OSError when the server can't be reached. The CLI uses urllib.
"""

import hashlib
import hmac
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from taskforge.clock import add_seconds
from taskforge.models import OutboxMessage

type Transport = Callable[[str, bytes, dict[str, str]], int]

MAX_ATTEMPTS = 6
FIRST_WAIT = 60


@dataclass
class DeliveryReport:
    delivered: list[str] = field(default_factory=list)
    retrying: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{len(self.delivered)} delivered, {len(self.retrying)} to retry, "
            f"{len(self.failed)} failed"
        )


def body_of(message: OutboxMessage) -> bytes:
    document = {
        "id": message.id,
        "event": message.event,
        "created_at": message.created_at,
        "data": message.payload,
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def urllib_transport(url: str, body: bytes, headers: dict[str, str]) -> int:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except urllib.error.URLError as exc:
        raise OSError(str(exc.reason)) from None


def deliver(tracker, transport: Transport = urllib_transport) -> DeliveryReport:
    report = DeliveryReport()
    now = tracker.clock()
    subscriptions = {s.id: s for s in tracker.subscriptions()}
    for message in tracker.outbox(pending_only=True):
        if message.next_attempt_at > now:
            continue
        subscription = subscriptions.get(message.subscription_id)
        if subscription is None or not subscription.active:
            message.failed = True
            message.last_error = "subscription removed or paused"
            tracker.webhooks.save_message(message)
            report.failed.append(message.id)
            continue
        body = body_of(message)
        headers = {
            "Content-Type": "application/json",
            "X-Taskforge-Event": message.event,
            "X-Taskforge-Signature": sign(subscription.secret, body),
        }
        message.attempts += 1
        try:
            status = transport(subscription.url, body, headers)
            error = "" if 200 <= status < 300 else f"HTTP {status}"
        except OSError as exc:
            error = str(exc) or "unreachable"
        if not error:
            message.delivered_at = now
            report.delivered.append(message.id)
        elif message.attempts >= MAX_ATTEMPTS:
            message.failed = True
            message.last_error = error
            report.failed.append(message.id)
        else:
            message.last_error = error
            message.next_attempt_at = add_seconds(now, FIRST_WAIT * 2 ** (message.attempts - 1))
            report.retrying.append(message.id)
        tracker.webhooks.save_message(message)
    return report
