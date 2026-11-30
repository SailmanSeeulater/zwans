# hirelane

A small applicant tracking system for a small hiring team: job openings, candidates,
applications moving through a pipeline, interviews and scorecards, offers, referrals,
notes and tags, search, emails to candidates through an outbox, CSV import and export,
reports, undo, backups and a GDPR "forget" for erasure requests. Everything lives in one
JSON file.

```
python -m hirelane job add "Data Analyst" --department Insights --openings 1
python -m hirelane candidate add "Ada Lovelace" --email ada@example.com --salary 55k
python -m hirelane apply c1 j1
python -m hirelane interview schedule a1 "2026-03-05 14:00" --interviewer kim
python -m hirelane scorecard submit i1 --rating 3 --recommendation yes
python -m hirelane offer create a1 --salary 60k --start 2026-05-01
python -m hirelane offer send o1
python -m hirelane search lovelace
python -m hirelane report funnel
python -m hirelane undo
```

`--db PATH` picks the data file (default `$HIRELANE_DB`, else `./hirelane.json`); `--json`
makes the commands that show things print JSON. `HIRELANE_NOW` (e.g.
`2026-03-01T09:00:00Z`) fixes the clock: time starts there and moves on by one second per
reading, for scripts and tests. Errors print `error: ...` on stderr and exit with 1.

## From Python

```python
from hirelane import Hirelane

hl = Hirelane.open("hirelane.json")          # or Hirelane.memory()
job = hl.add_job("Data Analyst", openings=1)
ada = hl.add_candidate("Ada Lovelace", emails=["ada@example.com"], salary_expectation=55000)
application = hl.apply(ada.id, job.id)
hl.schedule_interview(application.id, "2026-03-05T14:00:00Z", "kim")
hl.search("lovelace")                       # [Candidate(id="c1", ...)]
hl.undo()                                   # "schedule interview"
hl.save()
```

Every change goes through a `Hirelane` method (or a CLI command, which calls one) and is
one undo step. Ids are a prefix and a number: jobs `j1`, candidates `c1`, applications
`a1`, interviews `i1`, scorecards `s1`, offers `o1`, notes `n1`, referrals `r1`, outbox
messages `m1`. Ids sort by their number (`a2` before `a10`).

## What's in it

**Jobs** have a title, department, location, number of openings, hiring manager, a status
(`open` or `closed`), `opened_at` and `closed_at`. A job closes by hand or when it has as
many hires as openings.

**Candidates** have a name, email addresses (the first is the primary one; two active
candidates never share one), a phone number, date of birth, home address, a yearly salary
expectation (a whole number), a source (`linkedin`, `referral`, ...), tags, a status
(`active` or `forgotten`) and `created_at`.

**Applications** join a candidate to a job. Their stage starts at `applied` and moves
through `screen`, `interview` and `offer` (or back to an earlier open stage); `hired`,
`rejected` and `withdrawn` end it. Each keeps a history: one `{"stage", "at"}` per stage
entered. Rejecting or withdrawing an application cancels its scheduled interviews and
withdraws its open offers.

**Interviews** belong to an application and have an interviewer, a time, a duration, a kind
and a status (`scheduled`, `done`, `cancelled`). Scheduling one moves its application to
`interview` if it was earlier. An interviewer can't be in two scheduled interviews at once.
**Scorecards** belong to an interview: a rating from 1 to 4, a recommendation
(`strong_no`, `no`, `yes`, `strong_yes`) and comments. `merge_scorecards(keep, other)`
folds a duplicate scorecard into another and deletes it.

**Offers** belong to an application: a salary, a start date and a status (`draft`, `sent`,
`accepted`, `declined`, `withdrawn`). Sending an offer moves the application to `offer`;
accepting it moves the application to `hired` and closes the job if that fills it.

**Notes** are free text about a candidate; **referrals** record an employee vouching for a
candidate (a referred candidate without a source gets the source `referral`). **Tags** are
lower case words.

**Search** (`hl.search(text)`, `hirelane search`) finds candidates by their name, email
addresses, phone digits, tags, source, the text of their notes and the titles of the jobs
they applied for. Every word must match; the last may be the start of a word.

**The outbox**: scheduling an interview, sending an offer and rejecting an application
queue an email to the candidate; `hirelane deliver` sends them.

**Scheduled jobs**: `hirelane auto-reject` rejects applications that have sat in `applied`
for more than `stale_days` (30) with the reason `stale`; `hirelane remind` queues one
reminder per interview starting in the next `reminder_hours` (24) and notes it on the
interview (`reminded_at`). Settings live in an optional `hirelane.toml` next to the data
file.

**Import and export**: `hirelane import FILE` reads candidates from CSV (columns `id`,
`name`, `email`, `phone`, `birth_date`, `address`, `salary_expectation`, `source`, `tags`,
`job`; several values in a cell are separated by `;`). A row updates the candidate its
`id` names, or else the candidate who has one of its email addresses, or else creates one;
a `job` cell applies the candidate for that job. A bad row stops the whole import.
`hirelane export csv` writes the same columns, `hirelane export candidate ID` writes
everything about one candidate as JSON (`hirelane.io.json_export.candidate_document`), and
`hirelane export packet ID` writes a text summary for the interview panel
(`hirelane.io.packet.candidate_packet`).

**Reports** (`hirelane report ...`, or `hirelane.reports`): `funnel` (how many applications
reached each stage), `stages` (average days in each stage), `sources` (source of hire),
`interviewers` and `openings`.

**Undo**: `hl.undo()` / `hirelane undo` undoes the last change, up to 50 back, across runs
(the undo history is saved in the data file). `hirelane history` lists what it would undo.
Undo puts the data back as it was; messages already queued stay in the outbox.

**Forget**: `hl.forget_candidate(id)` / `hirelane forget ID` erases a candidate's personal
data: the name becomes `[forgotten]`; the emails, phone, date of birth, address, salary
expectation and tags are emptied; their notes are deleted and so are their queued
messages. The candidate and their applications, interviews, scorecards, offers and
referrals stay, so reports still add up. Forgetting drops the undo history (it holds old
copies of the candidate), so it can't be undone.

**Backups**: `hirelane backup` saves a copy of the data file in `backups/` next to it;
`hirelane restore FILE` brings one back (the restored file starts with no undo history).
From Python: `hirelane.store.backup.create_backup(store, folder, clock)` and
`restore(path, store)`.

## The data file

One JSON document:

```json
{"format": "hirelane", "version": 2,
 "tables": {"jobs": {"j1": {...}}, "candidates": {...}, "applications": {...}, ...},
 "undo": [...]}
```

The rows hold exactly these fields (`id` first):

| table          | fields                                                                                           |
|----------------|--------------------------------------------------------------------------------------------------|
| `jobs`         | id, title, department, location, openings, hiring_manager, status, opened_at, closed_at          |
| `candidates`   | id, name, emails, phone, birth_date, address, salary_expectation, source, tags, status, created_at |
| `applications` | id, candidate_id, job_id, stage, history, applied_at, reject_reason                              |
| `interviews`   | id, application_id, interviewer, at, duration, kind, status, reminded_at                         |
| `scorecards`   | id, interview_id, interviewer, rating, recommendation, comments, submitted_at                    |
| `offers`       | id, application_id, salary, start_date, status, created_at, sent_at, decided_at                  |
| `notes`        | id, candidate_id, text, at, edited_at                                                            |
| `referrals`    | id, candidate_id, referrer, job_id, at                                                           |
| `outbox`       | id, to, template, subject, body, status, attempts, created_at, sent_at, candidate_id             |

Files written by hirelane 1.x (version 1: one email per candidate, the salary as text, no
interviews or offers) still open; they are upgraded in memory and saved in the current
format. `tests/data/v1.json` is one.

## Layout

| path                 | what                                                          |
|----------------------|---------------------------------------------------------------|
| `hirelane/hirelane.py` | `Hirelane`, which wires everything together                 |
| `hirelane/models.py` | the records                                                   |
| `hirelane/services/` | the logic for each kind of record, forgetting, undo, emails   |
| `hirelane/index/`    | the in-memory search index and pipeline board                 |
| `hirelane/store/`    | the data file, upgrades of old files, backups                 |
| `hirelane/io/`       | CSV import and export, the JSON export, the candidate packet  |
| `hirelane/reports/`  | reports                                                       |
| `hirelane/jobs/`     | stale applications, interview reminders, sending the outbox   |
| `hirelane/cli/`      | the command line                                              |

## Tests

`python -m pytest`

## Audit trail

Today nobody can tell who changed what. hirelane 3.0 keeps an audit trail: every change to
the data records who made it, what changed and when, without copying anyone's sensitive
personal data into the trail.

### Who is acting

Every change is made by an **actor**, a name such as `sam` or `kim`.

- Python: `Hirelane.open(path, actor="sam")`, `Hirelane.memory(actor="sam")` (and the
  `Hirelane(...)` constructor) take an `actor`; `hl.actor` reads it and can be assigned;
  `with hl.acting_as("kim"): ...` acts as someone else for the block and puts the previous
  actor back afterwards, also when the block raises.
- CLI: the global option `--as NAME` (`hirelane --as kim apply c1 j1`), else the
  environment variable `HIRELANE_ACTOR`, else the default.
- The default, when no actor is given anywhere, is `unknown`. That is allowed.
- Leading and trailing spaces are removed; an actor that is empty after that is refused
  with `HirelaneError` (from the CLI: an error, non-zero exit).
- Some changes always have a fixed actor, whoever is acting: an import is made by
  `import:<file name>` (the file's name without its folder, e.g. `import:candidates.csv`),
  the stale-application job by `system:auto-reject` and the reminder job by
  `system:reminders`. Afterwards the actor is what it was before.
- The undo history shows who made each step: every entry of `hl.history()` gains an
  `"actor"` (the actor of the operation that made the step), and `hirelane history` prints
  each step as `AT  ACTOR  LABEL  (N rows)` (two spaces between the parts). Steps saved by
  older versions, which don't know, show `unknown`.

### What is recorded

The trail covers the rows of `jobs`, `candidates`, `applications`, `interviews`,
`scorecards`, `offers`, `notes` and `referrals`. The outbox, the undo history and settings
are not audited.

An **operation** is one call of a `Hirelane` method that changes data (one CLI command),
one import, one run of `auto-reject` or `remind`, or one undo. When a method calls others,
it is still one operation. An operation writes **one entry per record it changed**: a
record it created, deleted, or whose row is different at the end of the operation from
what it was at the start. A record changed and changed back within one operation, or
created and deleted within it, gets no entry. An operation that changes nothing writes
nothing, and an operation that fails (and so changes nothing) writes nothing.

Each entry has these fields:

| field         | value                                                                                 |
|---------------|---------------------------------------------------------------------------------------|
| `seq`         | 1, 2, 3, ... over the whole trail, in the order entries are written; never reused      |
| `op`          | the operation's number: 1, 2, 3, ... with no gaps; every entry of one operation has the same one |
| `at`          | when the operation happened; the same for every entry of one operation               |
| `actor`       | who made the change                                                                   |
| `action`      | what was done, from the table below; every entry of one operation has the operation's action, side effects included |
| `record_type` | `job`, `candidate`, `application`, `interview`, `scorecard`, `offer`, `note` or `referral` |
| `record_id`   | the record's id                                                                       |
| `candidate`   | the id of the candidate the record is about: the candidate itself; the `candidate_id` of an application, note or referral; the candidate of the application an interview or offer belongs to; the candidate of the interview a scorecard belongs to; `null` for a job. For a deleted record, worked out from the row as it was |
| `change`      | `created`, `updated` or `deleted`                                                     |
| `diff`        | `{field: [old, new]}` for every field of the row (except `id`) whose two values differ. A created record's old values are all `null`, a deleted record's new values are all `null`; a field missing from a row counts as `null`. Values are as in the data file (strings, numbers, lists, `null`) |

The entries of one operation are written in this order: by record type, in the order
`job`, `candidate`, `application`, `interview`, `scorecard`, `offer`, `note`,
`referral`; then by record id, by number (`a2` before `a10`). Their `seq` numbers follow
that order.

**Actions**:

| Python method                | CLI                    | action                    |
|------------------------------|------------------------|---------------------------|
| `add_job`                    | `job add`              | `job.create`              |
| `update_job`                 | `job update`           | `job.update`              |
| `close_job`                  | `job close`            | `job.close`               |
| `reopen_job`                 | `job reopen`           | `job.reopen`              |
| `add_candidate`              | `candidate add`        | `candidate.create`        |
| `update_candidate`           | `candidate update`     | `candidate.update`        |
| `tag`, `bulk_tag`            | `tag`                  | `candidate.tag`           |
| `untag`                      | `untag`                | `candidate.untag`         |
| `forget_candidate`           | `forget`               | `candidate.forget`        |
| `apply`                      | `apply`                | `application.create`      |
| `move`                       | `move`                 | `application.move`        |
| `reject`, `bulk_reject`      | `reject`               | `application.reject`      |
| `withdraw`                   | `withdraw`             | `application.withdraw`    |
| `schedule_interview`         | `interview schedule`   | `interview.schedule`      |
| `reschedule_interview`       | `interview reschedule` | `interview.reschedule`    |
| `cancel_interview`           | `interview cancel`     | `interview.cancel`        |
| `complete_interview`         | `interview done`       | `interview.complete`      |
| `submit_scorecard`           | `scorecard submit`     | `scorecard.submit`        |
| `merge_scorecards`           | `scorecard merge`      | `scorecard.merge`         |
| `create_offer`               | `offer create`         | `offer.create`            |
| `send_offer`                 | `offer send`           | `offer.send`              |
| `accept_offer`               | `offer accept`         | `offer.accept`            |
| `decline_offer`              | `offer decline`        | `offer.decline`           |
| `withdraw_offer`             | `offer withdraw`       | `offer.withdraw`          |
| `add_note`                   | `note add`             | `note.add`                |
| `edit_note`                  | `note edit`            | `note.edit`               |
| `delete_note`                | `note delete`          | `note.delete`             |
| `add_referral`               | `refer`                | `referral.add`            |
| `hirelane.io.csv_import.import_candidates` | `import` | `import`                 |
| `hirelane.jobs.run_auto_reject` | `auto-reject`       | `application.auto_reject` |
| `hirelane.jobs.run_reminders`   | `remind`            | `interview.remind`        |
| `undo`                       | `undo`                 | `undo`                    |

So accepting an offer that fills its job writes three entries, all with the action
`offer.accept`: the job (closed), the application (hired) and the offer (accepted), in that
order. The reminder job stays out of the undo history as before, but is audited.

**Undo** is audited like any other operation (action `undo`, the current actor), with one
entry per record the undo changed, seen from the undo: undoing the creation of a record
writes a `deleted` entry for it. Undo never removes or changes earlier entries.

An example: `kim` moves application `a3` from `applied` to `screen` (the application's
history gains a step):

```json
{"seq": 14, "op": 9, "at": "2026-03-02T10:15:00Z", "actor": "kim",
 "action": "application.move", "record_type": "application", "record_id": "a3",
 "candidate": "c2", "change": "updated",
 "diff": {"stage": ["applied", "screen"],
          "history": [[{"stage": "applied", "at": "2026-03-01T09:00:00Z"}],
                      [{"stage": "applied", "at": "2026-03-01T09:00:00Z"},
                       {"stage": "screen", "at": "2026-03-02T10:15:00Z"}]]}}
```

### Redaction

These fields are **sensitive**: a candidate's `phone`, `birth_date`, `address` and
`salary_expectation`, and an offer's `salary`. When one of them is in a diff (by the rule
above, comparing the real values), both its old and its new value are written as the text
`"[redacted]"`, even when one of them is `null` or empty. For example, a new phone number
shows as `"phone": ["[redacted]", "[redacted]"]`.

The real values of sensitive fields never appear anywhere in the trail: not in what
`hl.audit()` returns, the data file's `audit` section, `hirelane audit` (text or
`--json`), the audit export, the audit part of the candidate JSON export and the packet,
or backups' trails. Other fields are recorded as they are.

### Forgetting

`forget_candidate` also scrubs the trail, while keeping every entry:

1. The candidate's **personal strings** are their current name and email addresses, plus
   every string in the `name` diff values and every string inside the `emails` diff values
   of the trail's entries for that candidate record (so earlier names and addresses count
   too).
2. In every entry of the trail, whatever its record, a diff value equal to one of those
   strings becomes `"[forgotten]"`, and so does each element of a list value that is equal
   to one of them. Comparison is exact.
3. In the entries for the candidate's notes (`record_type` `note` and `candidate` the
   forgotten candidate), every `text` value that isn't `null` becomes `"[forgotten]"`.

Nothing else in the entries changes (`seq`, `op`, `at`, `actor`, `action`, ids,
`change`). The forget itself is written as usual (action `candidate.forget`: the
candidate `updated`, each of their notes `deleted`), and the same scrubbing applies to
those entries, so the candidate's entry shows `"name": ["[forgotten]", "[forgotten]"]`
and `"emails": [["[forgotten]", ...], []]`.

### Reading the trail

- Python: `hl.audit(record=None, candidate=None, actor=None, action=None, since=None)`
  returns the entries, in `seq` order, matching every filter given: `record` matches
  `record_id`, `candidate` matches `candidate`, `since` (a time like
  `2026-03-01T09:00:00Z`) keeps entries whose `at` is at or after it. Each entry is an
  `AuditEntry` (`from hirelane.audit import AuditEntry`) with the fields above as
  attributes and `to_dict()`, which gives the entry as it is stored.
- CLI: `hirelane audit [--record ID] [--candidate ID] [--actor NAME] [--action NAME]
  [--since TIME]` prints one line per entry:
  `SEQ AT ACTOR ACTION RECORD_TYPE:RECORD_ID CHANGE FIELDS`, separated by spaces, where
  `FIELDS` is the diff's field names joined by commas (values are never printed in this
  form). With `--json` it prints a JSON list of the entries as `to_dict()` gives them.
- `hirelane export audit [--out FILE]` (`hirelane.io.audit_export.audit_csv(hl)`) writes the
  whole trail as CSV with the columns `seq,op,at,actor,action,record_type,record_id,
  candidate,change,diff`, one row per entry in `seq` order; `candidate` is empty for
  `null` and `diff` is the diff as JSON text.
- The candidate JSON export gains a key `"audit"`: that candidate's entries (those whose
  `candidate` is them) as `to_dict()` gives them, in `seq` order.
- The candidate packet ends with a `History` section: a blank line, the line `History`,
  then that candidate's entries in `seq` order, one per line, each indented two spaces and
  in the CLI's line form. A candidate with no entries has no `History` section.

The trail is not searched: `search` works as before.

### Storage and backups

The data file becomes version 3, with the trail as a top-level list next to `tables` and
`undo`: `{"format": "hirelane", "version": 3, "tables": {...}, "undo": [...], "audit":
[...]}`, each entry stored as `to_dict()` gives it. Version 1 and 2 files open with an empty
trail and are saved as version 3. A backup holds the trail, and restoring it brings back
the backup's trail exactly (a backup without one restores an empty trail); the restore
itself writes no entry, and later entries carry on numbering after the restored ones.
