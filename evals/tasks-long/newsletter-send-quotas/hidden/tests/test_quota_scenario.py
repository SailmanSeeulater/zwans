"""Random histories of subscribing, form posts, imports, unsubscribing, coming back,
confirming, campaign and test sends, months passing, limit changes, undo and reopening,
checked after every step against quota_model.Model."""

import random

import pytest
from mailroom import FixedClock, Mailroom, forms
from mailroom.clock import month_of
from mailroom.errors import Duplicate, QuotaExceeded
from mailroom.io.csv_import import import_text
from quota_model import DOUBLE, LIST_ACCOUNT, Model

POOL = [f"e{n}@example.com" for n in range(9)]
TESTERS = ["t1@x.example", "T1@x.example", "t2@x.example", "t3@x.example"]
OPS = [
    "subscribe",
    "form",
    "import",
    "unsubscribe",
    "resubscribe",
    "confirm",
    "send",
    "test",
    "clock",
    "limit",
    "undo",
    "reopen",
]
WEIGHTS = [6, 3, 2, 3, 2, 2, 3, 2, 1, 1, 2, 1]


def setup(room: Mailroom) -> None:
    room.add_account("Acme Coffee")
    room.add_account("Bistro")
    room.add_list("a1", "News")
    room.add_list("a1", "Club", double_opt_in=True)
    room.add_list("a2", "Menu")
    room.set_limit("a1", "subscribers", 8)
    room.set_limit("a1", "messages", 12)
    room.set_limit("a2", "subscribers", 5)
    room.set_limit("a2", "messages", 6)


def check(room: Mailroom, model: Model, clock: FixedClock) -> None:
    month = month_of(clock())
    for account in ("a1", "a2"):
        assert room.usage(account) == model.usage_dict(account, month), account
        warned = [n.data for n in room.notices_of(account, "quota.warning")]
        assert warned == model.warnings[account], account
    real = {}
    for list_id in LIST_ACCOUNT:
        for subscriber in room.subscribers_of(list_id):
            real[subscriber.id] = (list_id, subscriber.email.lower(), subscriber.status)
    expected = {
        sid: (s["list"], s["email"], s["status"]) for sid, s in model.state.subscribers.items()
    }
    assert real == expected


def pick_subscriber(rng: random.Random, model: Model, statuses: tuple[str, ...]) -> str | None:
    found = sorted(
        (sid for sid, s in model.state.subscribers.items() if s["status"] in statuses),
        key=lambda sid: int(sid[1:]),
    )
    return rng.choice(found) if found else None


def step(op: str, rng: random.Random, room: Mailroom, model: Model, clock: FixedClock, path):
    list_id = rng.choice(sorted(LIST_ACCOUNT))
    account = LIST_ACCOUNT[list_id]
    month = month_of(clock())

    if op == "subscribe":
        email = rng.choice(POOL)
        if model.on_list(list_id, email):
            with pytest.raises((Duplicate, QuotaExceeded)):
                room.subscribe(list_id, email)
        elif not model.fits_subscribers(account, 1):
            with pytest.raises(QuotaExceeded):
                room.subscribe(list_id, email)
        else:
            added = room.subscribe(list_id, email)
            [sid] = model.add_subscribers(
                list_id, [email], "pending" if list_id in DOUBLE else "active"
            )
            assert added.id == sid

    elif op == "form":
        email = rng.choice(POOL).upper() if rng.random() < 0.3 else rng.choice(POOL)
        result = forms.submit(room, list_id, {"email": email})
        existing = model.on_list(list_id, email)
        status = "pending" if list_id in DOUBLE else "active"
        if existing and model.state.subscribers[existing]["status"] in ("pending", "active"):
            assert result.code == "already"
        elif not model.fits_subscribers(account, 1):
            assert result.code == "quota_exceeded"
        elif existing:
            assert result.code in ("subscribed", "confirm")
            model.come_back(existing, status)
        else:
            assert result.code in ("subscribed", "confirm")
            model.add_subscribers(list_id, [email], status)

    elif op == "import":
        emails = rng.sample(POOL, rng.randint(1, 4))
        rows = list(emails)
        if rng.random() < 0.4:
            rows.append(emails[0].upper())
        text = "email\n" + "".join(f"{row}\n" for row in rows)
        fresh = [e for e in emails if not model.on_list(list_id, e)]
        if not model.fits_subscribers(account, len(fresh)):
            with pytest.raises(QuotaExceeded) as refused:
                import_text(room, list_id, text)
            assert refused.value.requested == len(fresh)
        else:
            import_text(room, list_id, text)
            model.add_subscribers(
                list_id, fresh, "active"
            )  # rows that update count as a change too

    elif op == "unsubscribe":
        sid = pick_subscriber(rng, model, ("pending", "active"))
        if sid:
            room.unsubscribe(sid)
            model.set_status(sid, "unsubscribed")

    elif op == "resubscribe":
        sid = pick_subscriber(rng, model, ("unsubscribed",))
        if sid:
            owner = model.state.subscribers[sid]["account"]
            if model.fits_subscribers(owner, 1):
                room.resubscribe(sid)
                model.come_back(sid, "active")
            else:
                with pytest.raises(QuotaExceeded):
                    room.resubscribe(sid)

    elif op == "confirm":
        sid = pick_subscriber(rng, model, ("pending",))
        if sid:
            room.confirm(sid)
            model.set_status(sid, "active")

    elif op == "send":
        campaign = room.add_campaign(list_id, subject="Hello", body="...")
        model.remember()
        audience = model.active_on(list_id)
        if model.fits_messages(account, len(audience), month):
            sent = room.send(campaign.id)
            assert sent.recipients == audience
            model.send(account, len(audience), month, undoable=True)
        else:
            with pytest.raises(QuotaExceeded) as refused:
                room.send(campaign.id)
            assert refused.value.requested == len(audience)
            assert room.campaign(campaign.id).status == "draft"

    elif op == "test":
        campaign = room.add_campaign(list_id, subject="Test me", body="...")
        model.remember()
        addresses = rng.sample(TESTERS, rng.randint(1, 3))
        unique = len({a.lower() for a in addresses})
        if model.fits_messages(account, unique, month):
            assert len(room.send_test(campaign.id, addresses)) == unique
            model.send(account, unique, month, undoable=False)
        else:
            with pytest.raises(QuotaExceeded):
                room.send_test(campaign.id, addresses)

    elif op == "clock":
        if rng.random() < 0.5:
            clock.advance(hours=rng.randint(1, 30))
        else:
            year, number = int(month[:4]), int(month[5:7]) + 1
            if number == 13:
                year, number = year + 1, 1
            clock.set(
                f"{year}-{number:02d}-{rng.randint(1, 28):02d}T{rng.randint(0, 23):02d}:00:00Z"
            )

    elif op == "limit":
        name = rng.choice(["subscribers", "messages"])
        value = None if rng.random() < 0.15 else rng.randint(2, 14)
        room.set_limit(account, name, value)
        model.set_limit(account, name, value)

    elif op == "undo":
        if model.undo():
            room.undo()

    elif op == "reopen":
        room.save()
        room = Mailroom.open(path, clock=clock)
    return room


@pytest.mark.parametrize("seed_value", range(6))
def test_random_histories(seed_value, tmp_path) -> None:
    rng = random.Random(seed_value)
    clock = FixedClock("2026-03-10T09:00:00Z")
    path = tmp_path / "mailroom.json"
    room = Mailroom.open(path, clock=clock)
    setup(room)
    model = Model()
    model.state.limits = {
        "a1": {"subscribers": 8, "messages": 12},
        "a2": {"subscribers": 5, "messages": 6},
    }
    check(room, model, clock)
    for number in range(160):
        op = rng.choices(OPS, WEIGHTS)[0]
        room = step(op, rng, room, model, clock, path)
        try:
            check(room, model, clock)
        except AssertionError as exc:
            raise AssertionError(f"seed {seed_value}, step {number} ({op}): {exc}") from None
