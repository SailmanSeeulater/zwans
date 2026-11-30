"""Removing a record removes what hangs off it.

A site takes its assets and inspections with it, an asset its inspections, an inspection
its findings, a finding its photos. Children go first, so every listener sees a "removed"
event for each record, deepest first.
"""

from fieldbook.events import Bus, Event
from fieldbook.store import Store


def _drop(store: Store, bus: Bus, table: str, row: dict, kind: str) -> None:
    store.delete(table, row["id"])
    bus.publish(Event(f"{kind}.removed", row))


def remove_photo(store: Store, bus: Bus, photo_id: str) -> None:
    row = store.get("photos", photo_id)
    if row is not None:
        _drop(store, bus, "photos", row, "photo")


def remove_finding(store: Store, bus: Bus, finding_id: str) -> None:
    row = store.get("findings", finding_id)
    if row is None:
        return
    for photo in store.find("photos", finding_id=finding_id):
        remove_photo(store, bus, photo["id"])
    _drop(store, bus, "findings", row, "finding")


def remove_inspection(store: Store, bus: Bus, inspection_id: str) -> None:
    row = store.get("inspections", inspection_id)
    if row is None:
        return
    for finding in store.find("findings", inspection_id=inspection_id):
        remove_finding(store, bus, finding["id"])
    _drop(store, bus, "inspections", row, "inspection")


def remove_asset(store: Store, bus: Bus, asset_id: str) -> None:
    row = store.get("assets", asset_id)
    if row is None:
        return
    for inspection in store.find("inspections", asset_id=asset_id):
        remove_inspection(store, bus, inspection["id"])
    _drop(store, bus, "assets", row, "asset")


def remove_site(store: Store, bus: Bus, site_id: str) -> None:
    row = store.get("sites", site_id)
    if row is None:
        return
    for inspection in store.find("inspections", site_id=site_id):
        remove_inspection(store, bus, inspection["id"])
    for asset in store.find("assets", site_id=site_id):
        remove_asset(store, bus, asset["id"])
    _drop(store, bus, "sites", row, "site")
