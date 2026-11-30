"""Email addresses: checking and comparing them.

Addresses are compared ignoring case and surrounding spaces; they are stored as typed,
minus the spaces.
"""

import re

from mailroom.errors import Invalid

_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def clean(address: str) -> str:
    return address.strip()


def key(address: str) -> str:
    return address.strip().lower()


def is_valid(address: str) -> bool:
    return bool(_ADDRESS.match(clean(address)))


def check(address: str) -> str:
    address = clean(address)
    if not is_valid(address):
        raise Invalid(f"{address!r} is not an email address.")
    return address


def domain(address: str) -> str:
    return key(address).rpartition("@")[2]


def unique(addresses: list[str]) -> list[str]:
    """Drop repeats (ignoring case), keeping the first spelling of each."""
    seen: set[str] = set()
    kept = []
    for address in addresses:
        if key(address) not in seen:
            seen.add(key(address))
            kept.append(clean(address))
    return kept
