"""The Calendar tool: events written as an .ics file, which any calendar app opens.

An .ics file (RFC 5545, iCalendar) is plain text, so this needs no account and no network:
the model describes events, Zwans writes the file, and the person opens it in Apple
Calendar, Google Calendar or Outlook to add them. A release plan, an on-call rota, a study
schedule or the runs of a cron job become events in a calendar people already look at.

Times are taken in the time zone given, and the file carries that zone's rules (a
VTIMEZONE) so a calendar elsewhere shows them right, daylight saving included. With no
zone they're "floating": the same clock time wherever the calendar is, as a reminder to
take medicine at 9 is. All-day events are given as a date alone.

Read shows an .ics file as its events (read_calendar), rather than its raw lines.
"""

import hashlib
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.cron import next_runs, parse, time_zone

MAX_EVENTS = 500
MAX_CRON_RUNS = 100
MAX_SHOWN = 60  # events Read lists from a file
FOLD = 75  # octets per line, after which a line continues on the next
DURATION = re.compile(r"^\s*(?:(\d+)\s*d)?\s*(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?:in)?)?\s*$", re.I)
SIMPLE_REPEATS = {
    "daily": "FREQ=DAILY",
    "weekdays": "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
    "weekly": "FREQ=WEEKLY",
    "fortnightly": "FREQ=WEEKLY;INTERVAL=2",
    "monthly": "FREQ=MONTHLY",
    "yearly": "FREQ=YEARLY",
}
Repeat = Literal["", "daily", "weekdays", "weekly", "fortnightly", "monthly", "yearly"]


class CalendarEvent(BaseModel):
    title: str = Field(description="What it is, as the calendar shows it.")
    start: str = Field(
        default="",
        description='When it starts: "2027-03-01T09:30" for a time, "2027-03-01" for an '
        "all-day event. Left empty with cron, which gives the times instead.",
    )
    end: str = Field(
        default="",
        description="When it ends, in the same form. Left empty: duration, or an hour (a "
        "day for an all-day event).",
    )
    duration: str = Field(default="", description='How long, as "30m", "1h 30m" or "2d".')
    location: str = ""
    description: str = Field(default="", description="Notes shown with the event.")
    url: str = ""
    repeat: Repeat = Field(default="", description="How often it repeats.")
    rule: str = Field(
        default="",
        description="An RRULE for repeats the simple ones can't say, as \"FREQ=MONTHLY;"
        'BYDAY=1MO" (the first Monday of each month). Instead of repeat.',
    )
    until: str = Field(default="", description="The last date it repeats on.")
    count: int = Field(
        default=0, ge=0, le=1000, description="How many times it happens, for a repeat or cron."
    )
    cron: str = Field(
        default="",
        description='A cron expression ("0 9 * * 1-5") whose next runs become the events, '
        "count of them (10 if not given).",
    )
    reminders: list[int] = Field(
        default_factory=list, description="Minutes before the start to remind, as [10, 60]."
    )


class CalendarInput(BaseModel):
    path: str = Field(description="The .ics file to write, relative to the workspace.")
    events: list[CalendarEvent] = Field(description="The events, in any order.")
    name: str = Field(default="", description="The calendar's name, for apps that show one.")
    timezone: str = Field(
        default="",
        description='The IANA zone the times are in, as "Europe/Amsterdam". Give it for '
        "anything with people in several places; left empty, times float (the same clock "
        "time anywhere).",
    )


class CalendarTool:
    name = "Calendar"
    description = (
        "Write events to an .ics calendar file, which Apple Calendar, Google Calendar and "
        "Outlook open to add them. Give each event a title and a start (a date for all-day), "
        "and optionally an end or duration, location, notes, reminders, and a repeat (daily, "
        "weekdays, weekly, monthly, yearly, or an RRULE). An event with a cron expression "
        "becomes that schedule's next runs. Use it for plans, rotas, release dates or "
        "schedules the user wants in their calendar. Read shows an existing .ics as events."
    )
    input_model = CalendarInput
    read_only = False

    async def run(self, args: CalendarInput, ctx: ToolContext) -> ToolOutput:
        if not args.path.lower().endswith((".ics", ".ical", ".ifb", ".icalendar")):
            raise ToolError(f"Calendar files end in .ics; {args.path} doesn't.")
        if not args.events:
            raise ToolError("There are no events to write.")
        zone, zone_name = time_zone(args.timezone) if args.timezone else (None, "")
        stamp = datetime.now(UTC)
        built = [made for event in args.events for made in _expand(event, zone)]
        if len(built) > MAX_EVENTS:
            raise ToolError(
                f"That's {len(built)} events; at most {MAX_EVENTS}. Use a repeat instead of "
                "listing each one."
            )
        text = render(built, args.name, zone, zone_name, stamp)
        await ctx.executor.write_bytes(args.path, text.encode())
        return ToolOutput(content=_summary(args.path, built, zone_name))


class Built(BaseModel):
    """One event as it goes in the file: its times worked out."""

    title: str
    start: datetime | date
    end: datetime | date
    location: str = ""
    description: str = ""
    url: str = ""
    rule: str = ""
    reminders: list[int] = []


def _expand(event: CalendarEvent, zone: tzinfo | None) -> list[Built]:
    title = event.title.strip()
    if not title:
        raise ToolError("Every event needs a title.")
    if event.cron:
        if event.start or event.repeat or event.rule:
            raise ToolError(f"{title}: cron gives the times, so leave out start and repeat.")
        schedule, _ = parse(event.cron)
        count = min(event.count or 10, MAX_CRON_RUNS)
        # With no zone, the schedule runs on this machine's clock, and the times float.
        clock = zone or time_zone("")[0]
        runs, _ = next_runs(schedule, clock, datetime.now(UTC), count)
        length = _length(event, all_day=False) or timedelta(minutes=30)
        starts = [run.astimezone(clock).replace(tzinfo=None) for run in runs]
        return [_built(event, title, start, start + length, "") for start in starts]
    if not event.start:
        raise ToolError(f"{title}: give a start, or a cron expression.")
    start = _when(event.start, title)
    all_day = not isinstance(start, datetime)
    if event.end:
        end = _when(event.end, title)
        if isinstance(end, datetime) == all_day:
            raise ToolError(f"{title}: start and end must both be dates, or both times.")
        if all_day:
            end = end + timedelta(days=1)  # given the last day; iCalendar wants the day after
    else:
        default = timedelta(days=1) if all_day else timedelta(hours=1)
        end = start + (_length(event, all_day) or default)
    if end <= start:
        raise ToolError(f"{title}: it ends before it starts.")
    return [_built(event, title, start, end, _rule(event, title, zone))]


def _built(
    event: CalendarEvent, title: str, start: datetime | date, end: datetime | date, rule: str
) -> Built:
    if any(m < 0 for m in event.reminders):
        raise ToolError(f"{title}: reminders are minutes before the start, so 0 or more.")
    return Built(
        title=title,
        start=start,
        end=end,
        location=event.location.strip(),
        description=event.description.strip(),
        url=event.url.strip(),
        rule=rule,
        reminders=sorted(set(event.reminders)),
    )


def _when(text: str, title: str) -> datetime | date:
    text = text.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text)
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolError(
            f'{title}: {text!r} isn\'t a date or time; use "2027-03-01" or "2027-03-01T09:30".'
        ) from exc
    if moment.tzinfo is not None:
        raise ToolError(
            f"{title}: give times without an offset ({text}), and the zone in timezone."
        )
    return moment.replace(microsecond=0)


def _length(event: CalendarEvent, all_day: bool) -> timedelta | None:
    if not event.duration:
        return None
    found = DURATION.match(event.duration)
    if not found or not any(found.groups()):
        raise ToolError(f'{event.title}: duration {event.duration!r} should be like "1h 30m".')
    days, hours, minutes = (int(g or 0) for g in found.groups())
    length = timedelta(days=days, hours=hours, minutes=minutes)
    if all_day and (hours or minutes):
        raise ToolError(f"{event.title}: an all-day event lasts whole days.")
    if length <= timedelta(0):
        raise ToolError(f"{event.title}: duration must be more than nothing.")
    return length


def _rule(event: CalendarEvent, title: str, zone: tzinfo | None) -> str:
    if event.repeat and event.rule:
        raise ToolError(f"{title}: give repeat or rule, not both.")
    rule = SIMPLE_REPEATS.get(event.repeat, "") or event.rule.strip().removeprefix("RRULE:")
    if not rule:
        if event.until or event.count:
            raise ToolError(f"{title}: until and count are for an event that repeats.")
        return ""
    parts = dict(part.split("=", 1) for part in rule.split(";") if "=" in part)
    if "FREQ" not in parts or parts["FREQ"] not in (
        "SECONDLY",
        "MINUTELY",
        "HOURLY",
        "DAILY",
        "WEEKLY",
        "MONTHLY",
        "YEARLY",
    ):
        raise ToolError(f'{title}: the rule needs a FREQ, as "FREQ=WEEKLY;BYDAY=MO".')
    if event.count:
        rule += f";COUNT={event.count}"
    elif event.until:
        last = _when(event.until, title)
        if isinstance(last, datetime):
            last = last.date()
        # UNTIL is in UTC when the start has a zone; the end of that day covers the last one.
        if zone is not None:
            moment = datetime.combine(last, datetime.max.time().replace(microsecond=0), zone)
            rule += f";UNTIL={moment.astimezone(UTC):%Y%m%dT%H%M%SZ}"
        else:
            rule += f";UNTIL={last:%Y%m%d}T235959"
    return rule


# -- the file


def render(
    events: list[Built], name: str, zone: tzinfo | None, zone_name: str, stamp: datetime
) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Zwans//Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    if name:
        lines.append(f"X-WR-CALNAME:{_escape(name)}")
    tzid = ""
    if isinstance(zone, ZoneInfo):
        tzid = zone_name
        lines.append(f"X-WR-TIMEZONE:{tzid}")
        moments = [e.start for e in events if isinstance(e.start, datetime)]
        if moments:
            lines += _vtimezone(zone, tzid, min(moments), max(moments), any(e.rule for e in events))
    for index, event in enumerate(events):
        lines += _vevent(event, index, tzid, zone, stamp)
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)


def _vevent(event: Built, index: int, tzid: str, zone: tzinfo | None, stamp: datetime) -> list[str]:
    seed = f"{index}|{event.title}|{event.start.isoformat()}"
    uid = hashlib.sha1(seed.encode()).hexdigest()[:20]
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}@zwans",
        f"DTSTAMP:{stamp:%Y%m%dT%H%M%SZ}",
        _time("DTSTART", event.start, tzid, zone),
        _time("DTEND", event.end, tzid, zone),
        f"SUMMARY:{_escape(event.title)}",
    ]
    if event.rule:
        lines.append(f"RRULE:{event.rule}")
    if event.location:
        lines.append(f"LOCATION:{_escape(event.location)}")
    if event.description:
        lines.append(f"DESCRIPTION:{_escape(event.description)}")
    if event.url:
        lines.append(f"URL:{event.url}")
    for minutes in event.reminders:
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escape(event.title)}",
            f"TRIGGER:-PT{minutes}M",
            "END:VALARM",
        ]
    lines.append("END:VEVENT")
    return lines


def _time(prop: str, when: datetime | date, tzid: str, zone: tzinfo | None) -> str:
    if not isinstance(when, datetime):
        return f"{prop};VALUE=DATE:{when:%Y%m%d}"
    if tzid:
        return f"{prop};TZID={tzid}:{when:%Y%m%dT%H%M%S}"
    if zone is not None:  # UTC, or a zone with no name to give
        return f"{prop}:{when.replace(tzinfo=zone).astimezone(UTC):%Y%m%dT%H%M%SZ}"
    return f"{prop}:{when:%Y%m%dT%H%M%S}"  # floating


def _vtimezone(
    zone: ZoneInfo, tzid: str, first: datetime, last: datetime, repeats: bool
) -> list[str]:
    """The zone's offsets and the changes between them, from a year before the first event
    to a few years after the last (longer when something repeats), as calendars need."""
    begin = datetime(first.year - 1, 1, 1)
    end = datetime(last.year + (5 if repeats else 1), 12, 31)
    changes = list(_transitions(zone, begin, end))
    lines = ["BEGIN:VTIMEZONE", f"TZID:{tzid}"]
    if not changes:  # no daylight saving: one offset all along
        offset = zone.utcoffset(begin) or timedelta(0)
        name = zone.tzname(begin) or tzid
        return [*lines, *_offset_block("STANDARD", begin, offset, offset, name), "END:VTIMEZONE"]
    for at, before, after, name, dst in changes:
        kind = "DAYLIGHT" if dst else "STANDARD"
        lines += _offset_block(kind, at, before, after, name)
    return [*lines, "END:VTIMEZONE"]


def _offset_block(
    kind: str, at: datetime, before: timedelta, after: timedelta, name: str
) -> list[str]:
    return [
        f"BEGIN:{kind}",
        f"DTSTART:{at:%Y%m%dT%H%M%S}",
        f"TZOFFSETFROM:{_offset(before)}",
        f"TZOFFSETTO:{_offset(after)}",
        f"TZNAME:{name}",
        f"END:{kind}",
    ]


def _transitions(
    zone: ZoneInfo, begin: datetime, end: datetime
) -> Iterable[tuple[datetime, timedelta, timedelta, str, bool]]:
    """Each change of offset: when (local time, before it), the offsets either side, the
    new name, and whether it's daylight saving. Found a day at a time, then to the minute."""
    moment = begin.replace(tzinfo=zone).astimezone(UTC)
    stop = end.replace(tzinfo=zone).astimezone(UTC)
    offset = moment.astimezone(zone).utcoffset()
    while moment < stop:
        later = moment + timedelta(days=1)
        if later.astimezone(zone).utcoffset() != offset:
            low, high = moment, later
            while high - low > timedelta(minutes=1):
                middle = low + (high - low) / 2
                if middle.astimezone(zone).utcoffset() == offset:
                    low = middle
                else:
                    high = middle
            high = high.replace(second=0, microsecond=0)
            local = high.astimezone(zone)
            new = local.utcoffset() or timedelta(0)
            old = offset or timedelta(0)
            yield (
                (high + old).replace(tzinfo=None),
                old,
                new,
                local.tzname() or "",
                bool(local.dst()),
            )
            offset = new
        moment = later


def _offset(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    hours, minutes = divmod(abs(minutes), 60)
    return f"{sign}{hours:02d}{minutes:02d}"


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """A long line split every 75 octets, as iCalendar requires, never inside a character."""
    data = line.encode()
    if len(data) <= FOLD:
        return line
    parts: list[str] = []
    while data:
        size = FOLD if not parts else FOLD - 1  # a continuation starts with a space
        cut = min(size, len(data))
        while cut < len(data) and (data[cut] & 0xC0) == 0x80:
            cut -= 1  # back to the start of a character
        parts.append(data[:cut].decode())
        data = data[cut:]
    return "\r\n ".join(parts)


def _summary(path: str, events: list[Built], zone_name: str) -> str:
    where = f" ({zone_name})" if zone_name else " (floating: the same clock time anywhere)"
    lines = [f"Wrote {len(events)} event{'s' if len(events) != 1 else ''} to {path}{where}:"]
    for event in sorted(events, key=lambda e: _sort(e.start))[:MAX_SHOWN]:
        lines.append(f"- {_shown(event.start, event.end)}  {event.title}{_repeat(event.rule)}")
    if len(events) > MAX_SHOWN:
        lines.append(f"... and {len(events) - MAX_SHOWN} more")
    lines.append("Opening the file in a calendar app adds them.")
    return "\n".join(lines)


def _sort(when: datetime | date) -> datetime:
    return when if isinstance(when, datetime) else datetime(when.year, when.month, when.day)


def _shown(start: datetime | date, end: datetime | date) -> str:
    if not isinstance(start, datetime):
        last = end - timedelta(days=1)
        return f"{start:%a %Y-%m-%d}" + (f" to {last:%a %Y-%m-%d}" if last != start else "")
    assert isinstance(end, datetime)
    to = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%a %Y-%m-%d %H:%M}"
    return f"{start:%a %Y-%m-%d %H:%M} to {to}"


def _repeat(rule: str) -> str:
    if not rule:
        return ""
    for word, simple in SIMPLE_REPEATS.items():
        if rule == simple or rule.startswith(simple + ";"):
            rest = rule[len(simple) :].lstrip(";")
            return f" (repeats {word}{f', {rest}' if rest else ''})"
    return f" (repeats: {rule})"


# -- reading a file, for Read


def is_calendar(name: str, data: bytes) -> bool:
    return name.lower().endswith((".ics", ".ical")) and b"BEGIN:VCALENDAR" in data[:4096]


def read_calendar(data: bytes, name: str) -> ToolOutput:
    """An .ics file as its events, one a line, soonest first: what a model needs from a
    calendar export, without the time zone rules and IDs around them."""
    text = data.decode("utf-8", "replace").replace("\r\n", "\n")
    text = re.sub(r"\n[ \t]", "", text)  # lines folded onto the next are one again
    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    depth = 0  # inside a VALARM in an event
    calendar_name = ""
    for line in text.split("\n"):
        key, _, value = line.partition(":")
        prop, _, params = key.partition(";")
        prop = prop.upper()
        if prop == "BEGIN" and value.upper() == "VEVENT":
            current, depth = {}, 0
        elif prop == "BEGIN" and current is not None:
            depth += 1
        elif prop == "END" and value.upper() == "VEVENT" and current is not None:
            events.append(current)
            current = None
        elif prop == "END" and current is not None:
            depth -= 1
        elif current is not None and depth == 0:
            current.setdefault(prop, _unescape(value))
            if prop in ("DTSTART", "DTEND") and params:
                current.setdefault(f"{prop}-PARAMS", params)
        elif prop == "X-WR-CALNAME":
            calendar_name = _unescape(value)
    if not events:
        return ToolOutput(content=f"{name} is a calendar with no events.")
    events.sort(key=lambda e: e.get("DTSTART", ""))
    head = f"{name}: {calendar_name}, " if calendar_name else f"{name}: "
    lines = [f"{head}{len(events)} event{'s' if len(events) != 1 else ''}, by start."]
    for event in events[:MAX_SHOWN]:
        start = _read_time(event.get("DTSTART", ""), event.get("DTSTART-PARAMS", ""))
        end = _read_time(event.get("DTEND", ""), event.get("DTEND-PARAMS", ""))
        parts = [f"- {start}{f' to {end}' if end else ''}  {event.get('SUMMARY', '(no title)')}"]
        if event.get("LOCATION"):
            parts.append(f"at {event['LOCATION']}")
        if event.get("RRULE"):
            parts.append(f"(repeats: {event['RRULE']})")
        lines.append(" ".join(parts))
        if event.get("DESCRIPTION"):
            lines.append(f"    {event['DESCRIPTION'][:200].replace(chr(10), ' ')}")
    if len(events) > MAX_SHOWN:
        lines.append(f"... and {len(events) - MAX_SHOWN} more. Grep the file for the rest.")
    lines.append("That's the events in it; Grep or Bash show its raw lines.")
    return ToolOutput(content="\n".join(lines))


def _read_time(value: str, params: str) -> str:
    """20270301T093000 as 2027-03-01 09:30, with its zone when it names one."""
    if not value:
        return ""
    found = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2}))?(Z?)", value)
    if not found:
        return value
    year, month, day, hour, minute, utc = found.groups()
    shown = f"{year}-{month}-{day}"
    if hour:
        shown += f" {hour}:{minute}"
        zone = re.search(r"TZID=([^;:]+)", params)
        shown += " UTC" if utc else (f" {zone.group(1)}" if zone else "")
    return shown


def _unescape(text: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)
