"""Delivering the outbox.

`deliver(fx, send)` posts each due message to its subscription's URL through `send(url,
body, headers)`, which raises on failure. The body is the JSON
`{"event": ..., "payload": ..., "id": ...}`, signed with the subscription's secret in an
`X-Fixit-Signature` header (HMAC-SHA256, hex). A failed message is retried after 1, 5, 30
and 120 minutes, then marked failed.
"""

import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass

from fixit.clock import add_hours

type Sender = Callable[[str, bytes, dict[str, str]], None]


@dataclass
class DeliveryResult:
    sent: int = 0
    retrying: int = 0
    failed: int = 0


def body_of(message: dict) -> bytes:
    document = {"id": message["id"], "event": message["event"], "payload": message["payload"]}
    return json.dumps(document, sort_keys=True, ensure_ascii=False).encode("utf-8")


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def deliver(fx, send: Sender, now: str | None = None) -> DeliveryResult:
    now = now or fx.clock()
    result = DeliveryResult()
    retries = fx.settings.retry_seconds
    for message in fx.store.rows("outbox"):
        if message["status"] != "pending":
            continue
        if message.get("next_attempt_at") and message["next_attempt_at"] > now:
            continue
        subscription = fx.store.get("subscriptions", message["subscription_id"])
        if subscription is None:
            message["status"] = "failed"
            message["last_error"] = "subscription removed"
            fx.store.put("outbox", message)
            result.failed += 1
            continue
        body = body_of(message)
        headers = {
            "Content-Type": "application/json",
            "X-Fixit-Event": message["event"],
            "X-Fixit-Signature": sign(subscription["secret"], body),
        }
        message["attempts"] += 1
        try:
            send(subscription["url"], body, headers)
        except Exception as exc:  # noqa: BLE001 - any failure means "try again later"
            message["last_error"] = str(exc)[:200]
            if message["attempts"] > len(retries):
                message["status"] = "failed"
                result.failed += 1
            else:
                wait = retries[message["attempts"] - 1]
                message["next_attempt_at"] = add_hours(now, wait / 3600)
                result.retrying += 1
        else:
            message["status"] = "sent"
            message["last_error"] = ""
            result.sent += 1
        fx.store.put("outbox", message)
    return result
