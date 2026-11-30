import asyncio
from pathlib import Path
from typing import Any

import pytest

from zwans.executor.local import LocalExecutor
from zwans.policy.engine import Permissions
from zwans.policy.rules import Decision, Policy, PolicyFile
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.calendars import CalendarInput, CalendarTool, _fold, read_calendar
from zwans.tools.read import ReadInput, ReadTool


def make(tmp_path: Path, events: list[dict[str, Any]], **args: Any) -> tuple[str, str]:
    ctx = ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out"))
    given = CalendarInput.model_validate({"path": "plan.ics", "events": events, **args})
    output = asyncio.run(CalendarTool().run(given, ctx))
    return output.content, (tmp_path / "plan.ics").read_bytes().decode()


def unfolded(text: str) -> list[str]:
    return text.replace("\r\n ", "").split("\r\n")


def test_an_event_in_a_zone_carries_the_zones_rules(tmp_path: Path) -> None:
    summary, text = make(
        tmp_path,
        [{"title": "Release 2.0", "start": "2027-03-29T10:00", "duration": "45m"}],
        timezone="Europe/Amsterdam",
        name="Releases",
    )
    lines = unfolded(text)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-2] == "END:VCALENDAR" and lines[-1] == ""
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")  # CRLF only, as required
    assert "X-WR-CALNAME:Releases" in lines
    assert "DTSTART;TZID=Europe/Amsterdam:20270329T100000" in lines
    assert "DTEND;TZID=Europe/Amsterdam:20270329T104500" in lines
    assert any(line.startswith("UID:") for line in lines)
    assert any(line.startswith("DTSTAMP:") and line.endswith("Z") for line in lines)
    # The zone's own rules, so a calendar elsewhere places it right: in 2027 the clocks go
    # forward on 28 March (+0100 to +0200) and back on 31 October.
    assert "TZID:Europe/Amsterdam" in lines
    assert "DTSTART:20270328T020000" in lines
    assert "TZOFFSETFROM:+0100" in lines and "TZOFFSETTO:+0200" in lines
    assert "DTSTART:20271031T030000" in lines
    assert "Mon 2027-03-29 10:00 to 10:45  Release 2.0" in summary
    assert "Europe/Amsterdam" in summary


def test_all_day_events_and_floating_times(tmp_path: Path) -> None:
    _, text = make(
        tmp_path,
        [
            {"title": "Offsite", "start": "2027-05-03", "end": "2027-05-04"},
            {"title": "Take a break", "start": "2027-05-03T15:00"},
        ],
    )
    lines = unfolded(text)
    assert "DTSTART;VALUE=DATE:20270503" in lines
    assert "DTEND;VALUE=DATE:20270505" in lines  # the day after the last, as iCalendar has it
    assert "DTSTART:20270503T150000" in lines and "DTEND:20270503T160000" in lines  # an hour
    assert "BEGIN:VTIMEZONE" not in lines


def test_repeats_reminders_and_text_that_needs_escaping(tmp_path: Path) -> None:
    summary, text = make(
        tmp_path,
        [
            {
                "title": "Standup; daily, quick",
                "start": "2027-01-04T09:30",
                "duration": "15m",
                "repeat": "weekdays",
                "until": "2027-03-31",
                "reminders": [10, 5],
                "description": "Line one\nLine two",
            },
            {"title": "Planning", "start": "2027-01-04T14:00", "rule": "FREQ=MONTHLY;BYDAY=1MO"},
        ],
        timezone="UTC",
    )
    lines = unfolded(text)
    assert "SUMMARY:Standup\\; daily\\, quick" in lines
    assert "DESCRIPTION:Line one\\nLine two" in lines
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20270331T235959Z" in lines
    assert "RRULE:FREQ=MONTHLY;BYDAY=1MO" in lines
    assert lines.count("BEGIN:VALARM") == 2 and "TRIGGER:-PT5M" in lines
    assert "DTSTART:20270104T093000Z" in lines  # UTC times end in Z, with no zone block
    assert "(repeats weekdays" in summary


def test_a_cron_schedule_becomes_its_next_runs(tmp_path: Path) -> None:
    summary, text = make(
        tmp_path,
        [{"title": "Nightly backup", "cron": "0 2 * * *", "count": 3, "duration": "20m"}],
        timezone="America/New_York",
    )
    lines = unfolded(text)
    assert lines.count("BEGIN:VEVENT") == 3
    starts = [line for line in lines if line.startswith("DTSTART;TZID=America/New_York:")]
    assert len(starts) == 3 and all(line.endswith("T020000") for line in starts)
    assert "Wrote 3 events" in summary


def test_long_lines_fold_without_splitting_a_character() -> None:
    line = "DESCRIPTION:" + "é" * 80
    folded = _fold(line)
    parts = folded.split("\r\n")
    assert all(len(part.encode()) <= 75 for part in parts)
    assert all(part.startswith(" ") for part in parts[1:])
    assert "".join(part.removeprefix(" ") for part in parts) == line


@pytest.mark.parametrize(
    ("event", "problem"),
    [
        ({"title": "x", "start": "tomorrow"}, "isn't a date or time"),
        ({"title": "x", "start": "2027-01-02T10:00", "end": "2027-01-02T09:00"}, "ends before"),
        ({"title": "x", "start": "2027-01-02", "end": "2027-01-03T10:00"}, "both be dates"),
        ({"title": "x", "start": "2027-01-02T10:00+02:00"}, "without an offset"),
        ({"title": "x", "start": "2027-01-02T10:00", "rule": "BYDAY=MO"}, "needs a FREQ"),
        ({"title": "x", "start": "2027-01-02T10:00", "count": 3}, "repeats"),
        ({"title": "x", "start": "2027-01-02", "duration": "2h"}, "whole days"),
        ({"title": "x"}, "give a start"),
    ],
)
def test_mistakes_say_what_to_give_instead(
    tmp_path: Path, event: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ToolError, match=problem):
        make(tmp_path, [event])


def test_only_ics_files_and_known_zones(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match=r"end in \.ics"):
        ctx = ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out"))
        given = CalendarInput(path="plan.txt", events=[])
        asyncio.run(CalendarTool().run(given, ctx))
    with pytest.raises(ToolError, match="time zone"):
        make(tmp_path, [{"title": "x", "start": "2027-01-02T10:00"}], timezone="Mars/Olympus")


def test_read_shows_a_calendar_as_its_events(tmp_path: Path) -> None:
    make(
        tmp_path,
        [
            {"title": "Later", "start": "2027-06-01T09:00", "location": "Room 4, floor 2"},
            {"title": "Sooner", "start": "2027-02-01", "reminders": [30]},
        ],
        timezone="Europe/Amsterdam",
        name="Team",
    )
    ctx = ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out"))
    output = asyncio.run(ReadTool().run(ReadInput(path="plan.ics"), ctx))
    lines = output.content.splitlines()
    assert lines[0] == "plan.ics: Team, 2 events, by start."
    assert lines[1] == "- 2027-02-01 to 2027-02-02  Sooner"
    assert lines[2] == (
        "- 2027-06-01 09:00 Europe/Amsterdam to 2027-06-01 10:00 Europe/Amsterdam  Later "
        "at Room 4, floor 2"
    )
    # The alarm's own DESCRIPTION isn't taken for the event's.
    assert read_calendar(b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", "x.ics").content.endswith(
        "no events."
    )


def test_writing_a_calendar_is_judged_like_writing_a_file(tmp_path: Path) -> None:
    executor = LocalExecutor(tmp_path)
    for mode, expected in (("auto", Decision.ALLOW), ("ask", Decision.ASK)):
        policy = Policy.default()
        policy.add(PolicyFile(mode=mode), "test")
        permissions = Permissions(policy, lambda path: True, executor.relative, root=tmp_path)
        assert permissions.check(CalendarTool(), {"path": "plan.ics"}).decision == expected
