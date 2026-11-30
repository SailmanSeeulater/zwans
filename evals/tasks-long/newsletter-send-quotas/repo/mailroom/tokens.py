"""Tokens for links in emails and for API keys.

They are HMACs of what they stand for, so the same subscriber always gets the same
confirmation and unsubscribe links, and nothing has to be stored to check one.
"""

import hashlib
import hmac


def make(secret: str, purpose: str, subject: str, length: int = 20) -> str:
    digest = hmac.new(secret.encode(), f"{purpose}:{subject}".encode(), hashlib.sha256)
    return digest.hexdigest()[:length]


def confirm_token(secret: str, subscriber_id: str) -> str:
    return make(secret, "confirm", subscriber_id)


def unsubscribe_token(secret: str, subscriber_id: str) -> str:
    return make(secret, "unsubscribe", subscriber_id)


def api_token(secret: str, key_id: str, account_id: str) -> str:
    return "mr_" + make(secret, "key", f"{account_id}/{key_id}", length=32)


def same(first: str, second: str) -> bool:
    return hmac.compare_digest(first.encode(), second.encode())
