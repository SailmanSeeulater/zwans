# fixit

Maintenance requests and work orders for a small property manager: buildings and their
units, residents who report problems, work orders with a category, a priority and a
deadline, technicians with skills and working hours, visits booked into their calendars,
parts used, deadline warnings and escalations, webhooks, search, CSV import and export, a
JSON export, an iCalendar feed per technician, reports, undo and backups. Everything
lives in one JSON file.

```
python -m fixit building add "Elm Court" --address "1 Elm Street" --manager mia@elm.example
python -m fixit unit add b1 2A
python -m fixit tech add "Tom Baker" --skill plumbing --hours "mon-fri 08:00-16:00"
python -m fixit order add u1 "Leaking tap" --category plumbing --priority high --assignee t1
python -m fixit visit add wo1 2026-03-02T09:00 --minutes 90
python -m fixit order find "status:open assignee:t1 tap"
python -m fixit ical t1 --out tom.ics
python -m fixit report workload
python -m fixit jobs escalate
python -m fixit undo
```

`--db PATH` picks the data file (default `$FIXIT_DB`, else `./fixit.json`); `--json` makes
the commands that show things print JSON. `FIXIT_NOW` (e.g. `2026-03-02T08:00:00Z`) fixes
the clock: time starts there and moves on by one second per reading, for scripts and
tests. Errors print `error: ...` on stderr and exit with code 1; a command line argparse
can't read exits with argparse's code 2.

## From Python

```python
from fixit import Fixit

fx = Fixit.open("fixit.json")          # or Fixit.memory(clock=...)
elm = fx.add_building("Elm Court", "1 Elm Street", manager="mia@elm.example")
flat = fx.add_unit(elm.id, "2A")
tom = fx.add_technician("Tom Baker", skills=["plumbing"], hours="mon-fri 08:00-16:00")
order = fx.create_order(flat.id, "Leaking tap", category="plumbing", priority="high",
                        assignee=tom.id)
visit = fx.schedule_visit(order.id, "2026-03-02T09:00", minutes=90)
fx.complete_visit(visit.id, worked=75)
fx.use_part(order.id, "washer", 2)
fx.complete_order(order.id)
fx.find_orders("status:closed assignee:t1")
fx.undo()                              # "complete order"
fx.save()
```

Every change goes through a `Fixit` method (or a CLI command, which calls them) and is
one undo step. Ids are a prefix and a number: buildings `b1`, units `u1`, residents `r1`,
technicians `t1`, vendors `vn1`, work orders `wo1`, visits `v1`, part uses `p1`, webhook
subscriptions `wh1`. Errors are `fixit.errors.FixitError`s: `NotFound` for an id that
names nothing, `ValidationError` for a change that isn't allowed, `Conflict` (and its
subclass `OutsideHours`) for a visit that can't be booked, `ImportProblem` for a bad CSV
row.

## What's in it

**Buildings** have a name (unique, ignoring case), an address and a manager (an email
address); **units** belong to a building and have a label; **residents** live in a unit.

**Technicians** have a name, an email address, a phone number, skills (categories of
work: `plumbing`, `electrical`, `hvac`, `carpentry`, `appliance`, `general`) and working
hours, given as text like `"mon-fri 08:00-16:00, sat 09:00-12:00"` or as a dict
(`{"mon": "08:00-16:00"}`); no hours means they can be booked at any time. Technicians are
never deleted. `fx.deactivate_technician(id)` marks one inactive when they leave; it takes
them off every open order they are assigned to, as if `unassign` had been called on each
(in order id order), then sends `technician.deactivated`.

**Work orders** belong to a unit (and so a building), optionally name the resident who
reported them, and have a title, a description, a category, a priority (`emergency`,
`high`, `normal`, `low`), a status, the technician assigned to them (`order.assignee`, a
technician id or None) and a deadline (`due_at`). A technician can only be assigned to an
order if they are active and have the order's category among their skills (`general`
orders take anyone); changing the category of an open order checks its technician the
same way. Statuses:

- `new` until someone is assigned (`fx.assign(order_id, technician_id)`, or
  `assignee=` when creating it), then `assigned`;
- `scheduled` once a visit is booked; back to `assigned` when its last booked visit is
  cancelled;
- `in_progress` when a visit is completed or the order is started (`fx.start_order`);
- `on_hold` (`fx.hold_order`, or `fx.send_to_vendor`), and back (`fx.resume_order`);
- `done` (`fx.complete_order`) or `cancelled` (`fx.cancel_order`); both cancel the visits
  still booked and set `closed_at`.

Starting or completing an order, and booking a visit for it, need someone assigned.
`fx.unassign(order_id)` takes the technician off: an `assigned` or `scheduled` order goes
back to `new` and its booked visits are cancelled (cancelled this way, visits send no
`visit.cancelled`). Assigning the technician an order already has, or unassigning an order
with no one assigned, changes nothing. Every order keeps a log (`fx.order_log(id)`).

**Deadlines**: an order's deadline is its creation time plus the SLA hours for its
priority (emergency 4, high 24, normal 72, low 168; `fixit.toml` next to the data file
can change them). Changing the priority moves the deadline, still counted from the
creation time.

**Visits** book the order's technician from `start` (`"2026-03-02T09:00"`, UTC) for some
minutes. A visit can't be booked outside the technician's working hours (`OutsideHours`)
or overlapping another visit booked for them (`Conflict`; back to back is fine). Both
errors have `technician_ids`, the technicians who can't make it. Moving a visit
(`fx.reschedule_visit`) checks the same way. When an order is assigned to someone else,
its booked visits move to the new technician, who is checked against each of them first;
if they can't make one, the assignment is refused. `fx.visits(order_id=...,
technician_id=..., status=...)` lists visits by start time.

**Parts**: `fx.use_part(order_id, part, quantity, technician_id=None)` records parts used
on an order; the technician defaults to the order's and must be the order's.

**Notices** are short messages for people, kept in the data file for the SMS and email
gateway to pick up: `fx.notices(to=..., kind=...)`. `to` is a technician id, `dispatch`
or `manager:<building id>`. They come from two jobs:

- `fixit jobs escalate` (`fixit.jobs.escalation.run_escalations(fx, now=None)`), for every
  open order that isn't on hold: with less than a quarter of its SLA time left, one
  `due_soon` notice to its technician (or to `dispatch` if no one is assigned), once; past
  its deadline (level 1), one `overdue` notice to its technician, then one to `dispatch`;
  past its deadline by its SLA hours again (level 2), one `escalated` notice to its
  technician, one to `dispatch`, then one to the building's manager. Each level is
  notified once, and an order that jumps straight to level 2 only gets level 2's notices.
  Each escalation also sends an `order.escalated` webhook.
- `fixit jobs remind DAY` (`fixit.jobs.reminders.run_reminders(fx, day)`): one
  `visit_reminder` notice per visit booked on that day, to its technician, in start order.

**Search** (`fx.search(text)`, `fixit search`) finds orders by their id, title,
description, category, building name, unit label, resident name and the name of their
technician. Every word must match; the last may be the start of a word. Renaming a
building or a technician is reflected at once.

**Queries** (`fx.find_orders(query)`, `fixit order find`) combine search words with
filters: `status:` (a status, `open` or `closed`), `priority:`, `category:`, `building:`,
`unit:`, `assignee:` (a technician id, or `none` for orders with no one assigned) and
`overdue:yes`. `fx.list_orders(status=, building_id=, priority=, assignee=)` and
`fixit order list --status/--building/--priority/--assignee` filter the same way, and
`fx.technician_orders(id)` / `fixit tech orders ID` list a technician's open orders.

**Webhooks**: `fx.subscribe(url, events, technician_id=None)` subscribes a URL to some
events (or `"*"`), optionally only those about one technician. The events are
`order.created`, `order.updated`, `order.assigned`, `order.status_changed`,
`order.escalated`, `visit.scheduled`, `visit.rescheduled`, `visit.completed`,
`visit.cancelled`, `technician.created`, `technician.updated` and
`technician.deactivated`. Each change puts one message per interested subscription in the
outbox (`fx.outbox()`), in the same step; `fixit jobs deliver` sends them (signed,
retried with backoff). Payloads use the shapes in `fixit/payloads.py`: an order event's
payload is `{"order": {...}}` (plus `"changed"` for `order.updated`, `"from"` for
`order.status_changed`, `"level"` for `order.escalated`, and `"previous"`, the technician
the order had before, for `order.assigned`, which every assignment and unassignment
sends); a visit event's is `{"visit": {...}}`. An order event is about the order's
technician (and `order.assigned` also about the previous one); a visit event is about the
visit's technician.

**Import and export**: `fixit import FILE` (`fixit.io.csv_import.import_orders(fx,
text_or_path)`) reads orders from CSV. Columns, with the other names the importer
accepts: `id` (`order`, `order_id`), `unit` (`unit_id`), `title` (`summary`, `subject`),
`description` (`details`, `notes`), `category` (`trade`), `priority` (`urgency`),
`resident` (`resident_id`), `assignee` (`technician`, `assigned_to`, `tech`). Technicians
can be given by id or by name. A row whose `id` names an order updates it (an empty cell
leaves that field as it is; the row counts as updated whether or not anything changed);
any other row creates an order. The import is one undo step, and the first bad row stops
it with an `ImportProblem` naming its line (the header is line 1); nothing from the file
is kept then. `fixit export csv` (`fixit.io.csv_export.csv_text(fx)`) writes the columns
`id,building,unit,title,category,priority,status,assignee,created_at,due_at,closed_at`.
`fixit export json` (`fixit.io.json_export.export_document(fx)`) writes buildings,
technicians and every order with its visits and parts.

**Calendar**: `fixit ical TECH` (`fixit.io.ical.feed(fx, technician_id)`) writes an
iCalendar feed with one event per visit booked for the technician (UID `<visit id>@fixit`).

**Reports** (`fixit report ...`, or the modules in `fixit/reports/`, each with a builder,
`to_dict` and `render`):

- `workload` (`workload.workload(fx, start=None, end=None)`): one row per active
  technician, in id order, with `technician_id`, `name`, `open_orders` (open orders
  assigned to them), and `visits`, `booked_minutes` and `worked_minutes` for their booked
  and done visits starting in the period (both dates included);
- `sla` (`sla.sla_report(fx, start=None, end=None)`): done orders closed in the period that
  met or missed their deadline, `by_priority`, `by_technician` (the technician assigned
  when the order was done) and in `total`, each with `closed`, `met` and `breached`, plus
  `overdue_now`;
- `buildings` (`buildings.open_by_building(fx)`): per building, open orders, by priority,
  how many have no one assigned (`unassigned`) and how many are overdue;
- `parts` (`parts.parts_report(fx)`): quantities used per part and per technician.

**Undo**: `fx.undo()` / `fixit undo` undoes the last change, whatever it was; it can be
repeated, up to 50 changes back, and works across runs because the undo history is saved
in the data file. `fixit history` shows what it would undo. Notices and outbox messages
already written stay.

**Backups**: `fixit backup` saves a copy of the data file in `backups/` next to it;
`fixit restore FILE` brings one back (with no undo history). A restore first runs the same
checks as `fixit check` and refuses a backup with problems.

**Checks**: `fixit check` (`fixit.jobs.integrity.check(fx)`) lists inconsistencies, one
line each naming the record and what's wrong: a unit or order pointing at something that
doesn't exist, an order assigned to a technician who doesn't exist (or, if the order is
open, isn't active), a visit whose technician doesn't exist, and a booked visit that
doesn't book its order's technician or belongs to a closed order.

## The data file

One JSON document:

```json
{"format": "fixit", "version": 2,
 "tables": {"orders": {"wo1": {...}}, "technicians": {...}, "visits": {...}, ...},
 "undo": [...]}
```

Files written by fixit 1.x (version 1: tables as lists, the technician of an order or
visit called `tech`) still open; they are upgraded in memory and saved in the current
format. `tests/data/` holds old files.

## Layout

| path              | what                                                          |
|-------------------|---------------------------------------------------------------|
| `fixit/app.py`    | `Fixit`, which wires everything together                      |
| `fixit/models.py` | the records                                                   |
| `fixit/services/` | orders, technicians, visits, parts, notices, webhooks, undo   |
| `fixit/index/`    | the in-memory search and assignment indexes                   |
| `fixit/store/`    | the data file, upgrades of old files, backups                 |
| `fixit/io/`       | CSV import and export, the JSON export, the iCalendar feed    |
| `fixit/reports/`  | reports                                                       |
| `fixit/jobs/`     | escalations, reminders, webhook delivery, consistency checks  |
| `fixit/cli/`      | the command line                                              |

## Tests

`python -m pytest`

## Work crews

Bigger jobs need more than one person: a boiler swap takes a plumber and an electrician, a
ceiling repair two carpenters. From now on an order is assigned to a **crew**: one or more
technicians, in order, the first of whom is the **lead**. An order with no one assigned has
an empty crew. These are the rules.

### The model

- `order.assignees` is the crew: a list of technician ids, lead first, no repeats; `[]`
  when no one is assigned.
- `order.assignee` stays, read-only: the lead's id (`assignees[0]`), or None for an
  empty crew.
- A visit books the whole crew: `visit.technician_ids` lists the technicians it books, in
  crew order. `visit.technician_id` stays, read-only: the first of them, or None.

### Changing the crew

| call | does |
|---|---|
| `fx.create_order(..., assignees=[...])` | creates the order with that crew (`assignee=` still works and means a crew of one; giving both is a `ValidationError`) |
| `fx.assign(order_id, technician_id)` | as before: the crew becomes exactly `[technician_id]` |
| `fx.set_crew(order_id, technician_ids)` | the crew becomes exactly that list (`[]` is the same as `unassign`) |
| `fx.add_to_crew(order_id, technician_id)` | adds a member at the end |
| `fx.remove_from_crew(order_id, technician_id)` | takes a member off; if it was the lead, the next member becomes the lead; removing the last member leaves the crew empty, as `unassign` does |
| `fx.set_lead(order_id, technician_id)` | moves a member to the front; the others keep their order |
| `fx.unassign(order_id)` | empties the crew |

Each returns the order as it is afterwards and is one undo step. They raise, and change
nothing, when:

- a technician id names no technician: `NotFound`;
- a technician is inactive, or lacks the order's category among their skills (every
  member needs it; `general` orders take anyone): `ValidationError`;
- a list names a technician twice, `add_to_crew` names a member, or `remove_from_crew` /
  `set_lead` names someone who isn't a member: `ValidationError`;
- the order is `done` or `cancelled`: `ValidationError`.

A call that leaves the crew exactly as it was (same technicians in the same order)
changes nothing: no event, no log entry, no undo step. Otherwise:

- a crew that goes from empty to non-empty moves a `new` order to `assigned`;
- a crew that becomes empty cancels the order's booked visits (sending no
  `visit.cancelled`) and moves an `assigned` or `scheduled` order back to `new`, as
  `unassign` always has;
- other statuses don't change. Starting or completing an order and booking a visit need a
  non-empty crew. Changing the category of an open order checks every member's skills.

### Visits

- `fx.schedule_visit` books every member of the crew. Each member is checked in crew
  order: first working hours, then clashes with other visits booked for them. If any
  member is outside their hours, it raises `OutsideHours` whose `technician_ids` lists
  every member who is (in crew order); otherwise, if any member has a clashing visit, it
  raises `Conflict` whose `technician_ids` lists every member who has one (in crew
  order). The error's message names every technician in its `technician_ids`.
- A booked visit always books the order's current crew. When the crew changes, every
  booked visit of the order changes with it, to the new crew in the new order. Members
  who join are checked against each booked visit of the order first (hours, then clashes;
  the order's own visits never count as clashes; members already on the crew aren't
  checked again); if any can't make one, the change is refused with the same errors,
  listing only the joining members who can't. Done and cancelled visits keep the
  technicians they had.
- `fx.reschedule_visit` checks every technician the visit books, the same way.
- `fx.visits(technician_id=X)` lists the visits that book X, alone or with others.

### Everything else that knew "the technician"

- **Deactivating** a technician takes them off the crew of every open order they're on, in
  order id order, exactly as `remove_from_crew` would (the next member becomes lead; a
  crew left empty sends its order back to `new` and cancels its booked visits; the order's
  remaining booked visits keep the rest of the crew). Done and cancelled orders keep their
  crews. Events: one `order.assigned` per changed order, in order id order, then
  `technician.deactivated`.
- **Parts**: `use_part`'s technician defaults to the lead and may be any member of the
  crew; anyone else is a `ValidationError`.
- **Notices**: wherever a notice went to the order's technician, it now goes to every
  member of the crew, one notice each, in crew order, before the notices to dispatch and
  the manager. A `due_soon` notice for an order with an empty crew still goes to
  `dispatch`. Visit reminders go to every technician the visit books: visits in start
  order, and for each visit its technicians in crew order.
- **Filters and lookups**: `assignee:X` in queries, `list_orders(assignee=X)`,
  `fixit order list --assignee X`, `technician_orders(X)` and `fixit tech orders X` match
  orders that have X anywhere in their crew; `assignee:none` / `assignee="none"` match
  orders with an empty crew.
- **Search** finds an order by the name of any member of its crew; renaming a technician
  updates every order they're on.
- **Reports**: in `workload`, `open_orders` counts an open order for every member of its
  crew, a new field `leading` counts the open orders the technician leads, and a visit
  counts in full (`visits`, `booked_minutes`, `worked_minutes`) for every technician it
  books. In `sla`, `by_technician` counts a done order for every member of its crew.
  `buildings`' `unassigned` counts open orders with an empty crew.
- **Webhooks**: order payloads keep `"assignee"` (the lead, or null) and add
  `"assignees"` (the crew); visit payloads keep `"technician_id"` (the first, or null)
  and add `"technician_ids"`. Every change of crew (all the calls above, deactivation
  included) sends one `order.assigned`, whose payload keeps `"previous"` (the lead before,
  or null) and adds `"previous_assignees"` (the crew before). An order event is about
  every member of the order's crew after the change, and an `order.assigned` also about
  every member of the crew before; a visit event is about every technician the visit
  books. `order.created` for an order created with a crew sends no `order.assigned`.
- **CSV export**: a new column `assignees`, right after `assignee`, holds the crew's ids
  joined by `;` in crew order; `assignee` holds the lead (empty for an empty crew).
- **CSV import**: the old columns (`assignee`, `technician`, `assigned_to`, `tech`) still
  name one technician. New columns `assignees` or `crew` name a crew: technicians (ids or
  names) separated by `;`, in crew order. When a file has a new column, the old ones are
  ignored. A new order gets that crew (an empty cell: no one assigned); in an updated row
  a non-empty cell sets the crew to exactly the technicians listed and an empty one leaves
  it alone. Crew problems stop the import with an `ImportProblem` naming the line, like
  any other.
- **JSON export**: orders get `"assignees"` next to `"assignee"`, and visits
  `"technician_ids"` next to `"technician_id"`, with the same meaning as in payloads.
- **Calendar**: a technician's feed has every booked visit that books them, alone or
  with others.
- **Checks**: `fixit check` reports, one line each naming the record and the technician,
  a crew member or visit technician who doesn't exist, an inactive member on an open
  order, and a booked visit whose technicians aren't exactly its order's crew (naming the
  technicians it books and the order's crew).
- **CLI**: `fixit order add ... --assignee T` can be repeated (crew order).
  `fixit order assign ID TECH [TECH ...]` sets the crew to exactly those technicians.
  New: `fixit crew add ID TECH`, `fixit crew remove ID TECH`, `fixit crew lead ID TECH`.
  Technicians can be given by id or name everywhere. `fixit order show` prints the crew
  in place of the `Assignee:` line, as `Crew: Tom Baker (t1, lead), Ann Lee (t2)`, or
  `Crew: -` for an empty crew. `--json` output of orders and visits uses the payload
  shapes above.

### The data file

The data file becomes version 3. Orders store `"assignees"` (a list) and no longer have
an `"assignee"` key; visits store `"technician_ids"` and no longer have a
`"technician_id"` key. Version 1 and 2 files still open: an order's single technician
becomes a crew of one (none becomes `[]`), and a visit's technician a list of one. That
includes the rows saved in the undo history, so undoing a change made before the upgrade
puts back the order with its one technician as a crew of one. Backups made by older
versions still restore. Files are saved as version 3.
