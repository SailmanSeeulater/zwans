from conftest import seed
from mailroom.reports import (
    account_report,
    campaign_report,
    list_growth,
    render_account_report,
    render_campaign_report,
)


def test_the_account_report(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["cy"])
    room.send_test(ids["draft"], ["me@acme.example"])
    room.send(ids["draft"])
    report = account_report(room, ids["account"])
    assert report["plan"] == "free"
    assert report["limits"] == {"subscribers": 250, "messages": 1000, "api_per_minute": 30}
    assert report["lists"] == 2
    assert report["subscribers"] == {"pending": 1, "active": 2, "unsubscribed": 1, "bounced": 0}
    assert report["campaigns"]["sent"] == 1
    assert report["messages_by_month"] == {
        "2026-03": {"campaign": 2, "test": 1, "autoresponder": 0, "confirmation": 1}
    }
    text = "\n".join(render_account_report(report))
    assert "Acme Coffee  [a1]  plan free" in text


def test_the_campaign_report(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    room.bounce("bob@example.com")
    room.unsubscribe(ids["cy"])
    report = campaign_report(room, ids["draft"])
    assert (report["recipients"], report["bounced"], report["queued"]) == (3, 1, 2)
    assert report["unsubscribed"] == 1
    assert report["bounce_rate"] == round(1 / 3, 4)
    assert "unsubscribed" in "\n".join(render_campaign_report(report))


def test_list_growth(room, clock) -> None:
    ids = seed(room)
    clock.set("2026-04-02T10:00:00Z")
    room.subscribe(ids["news"], "dee@example.com")
    room.unsubscribe(ids["bob"])
    months = list_growth(room, ids["news"])["months"]
    assert months == [
        {"month": "2026-03", "joined": 3, "left": 0, "total": 3},
        {"month": "2026-04", "joined": 1, "left": 1, "total": 3},
    ]
