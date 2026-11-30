import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from mailroom import FixedClock, Mailroom
from mailroom.api import Api
from mailroom.cli.main import main

DATA = Path(__file__).parent / "data"
START = "2026-03-10T09:00:00Z"


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(START)


@pytest.fixture
def room(clock: FixedClock) -> Mailroom:
    return Mailroom.memory(clock=clock)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "mailroom.json"


@pytest.fixture
def old_file(tmp_path: Path) -> Callable[[str], Path]:
    """old_file("mailroom-v1.json") -> a copy of that data file, safe to change."""

    def copy(name: str) -> Path:
        target = tmp_path / name
        shutil.copy(DATA / name, target)
        return target

    return copy


@pytest.fixture
def cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Callable:
    """cli("sub", "add", ...) -> (exit code, stdout, stderr), on a data file of its own."""
    target = tmp_path / "cli.json"
    monkeypatch.setenv("MAILROOM_NOW", START)
    monkeypatch.delenv("MAILROOM_DB", raising=False)
    monkeypatch.delenv("MAILROOM_ACCOUNT", raising=False)

    def run(*argv: str) -> tuple[int, str, str]:
        capsys.readouterr()
        try:
            code = main(["--db", str(target), *argv])
        except SystemExit as exc:  # argparse
            code = exc.code
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    run.path = target
    return run


class Client:
    """Calls an Api the way an HTTP client would, with one key."""

    def __init__(self, api: Api, token: str | None) -> None:
        self.api = api
        self.token = token

    def __call__(self, method: str, path: str, body: dict | None = None, token=None) -> dict:
        token = token or self.token
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.api.handle({"method": method, "path": path, "headers": headers, "body": body})


def client(room: Mailroom, account_id: str = "a1") -> Client:
    key = room.add_key(account_id, "tests")
    return Client(Api(room), key.token)


def seed(room: Mailroom) -> dict[str, str]:
    """One account with two lists, a few subscribers, a template, a segment and a draft.

    news (l1, no double opt-in): ada (vip, Berlin), bob, cy; club (l2, double opt-in):
    ada again, pending. The segment picks vips; the campaign is a draft to news.
    """
    acme = room.add_account("Acme Coffee", owner_email="owner@acme.example")
    news = room.add_list(acme.id, "News", from_email="news@acme.example")
    club = room.add_list(acme.id, "Club", double_opt_in=True)
    ada = room.subscribe(
        news.id, "ada@example.com", name="Ada", tags=["vip"], fields={"city": "Berlin"}
    )
    bob = room.subscribe(news.id, "bob@example.com", name="Bob")
    cy = room.subscribe(news.id, "cy@example.com")
    ada_club = room.subscribe(club.id, "ada@example.com", name="Ada")
    welcome = room.add_template(acme.id, "welcome", 'Welcome, {{ name|default:"friend" }}', "Hi!")
    vips = room.add_segment(news.id, "vips", ["tag=vip"])
    draft = room.add_campaign(news.id, subject="March beans for {{ name }}", body="Fresh beans")
    return {
        "account": acme.id,
        "news": news.id,
        "club": club.id,
        "ada": ada.id,
        "bob": bob.id,
        "cy": cy.id,
        "ada_club": ada_club.id,
        "welcome": welcome.id,
        "vips": vips.id,
        "draft": draft.id,
    }


def limit(room: Mailroom, account_id: str = "a1", **limits: int | None) -> None:
    """limit(room, subscribers=5, messages=10): override some of an account's limits."""
    for name, value in limits.items():
        room.set_limit(account_id, name, value)


def fill(room: Mailroom, list_id: str, count: int, prefix: str = "p") -> list[str]:
    """Add `count` subscribers (p0@example.com, p1@...) to a list, one call each."""
    return [room.subscribe(list_id, f"{prefix}{n}@example.com").id for n in range(count)]


def warnings(room: Mailroom, account_id: str = "a1", name: str | None = None) -> list[dict]:
    """The data of the account's quota.warning notices, oldest first."""
    return [
        notice.data
        for notice in room.notices_of(account_id, "quota.warning")
        if name is None or notice.data["limit"] == name
    ]


def counted(room: Mailroom, account_id: str = "a1") -> list:
    """The account's outbox messages other than confirmations."""
    return [m for m in room.outbox(account_id) if m.kind != "confirmation"]
