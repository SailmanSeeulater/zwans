# fieldbook

Site inspections on a tablet: the sites an inspection firm looks after and the assets at
them, checklists (templates), inspections with their answers and scores, findings with
severities and photos, inspectors, tags, search, CSV import and export, a printable report,
a few reports, undo and backups. Everything lives in one JSON file.

```
python -m fieldbook site add "Harbour depot" --address "1 Quay Road" --region north --tag port
python -m fieldbook asset add s1 "Boiler 1" --kind boiler --serial BX-100
python -m fieldbook template add "Boiler room" --question "valve: Safety valve works"
python -m fieldbook inspector add "Kim Novak" --email kim@fieldwork.example
python -m fieldbook inspection plan s1 t1 --asset a1 --inspector u1 --date 2026-03-02
python -m fieldbook inspection answer i1 valve=yes
python -m fieldbook finding add i1 "Leak at the return pipe" --severity high
python -m fieldbook inspection complete i1
python -m fieldbook search leak
python -m fieldbook report findings
python -m fieldbook undo
```

`--db PATH` picks the data file (default `$FIELDBOOK_DB`, else `./fieldbook.json`);
`--json` makes the commands that show things print JSON. `FIELDBOOK_NOW` (e.g.
`2026-03-01T09:00:00Z`) fixes the clock: time starts there and moves on by one second per
reading, for scripts and tests. Errors print `error: ...` and exit with a non-zero status.

## From Python

```python
from fieldbook import Fieldbook

fb = Fieldbook.open("fieldbook.json")      # or Fieldbook.memory()
site = fb.add_site("Harbour depot", region="north", tags=["port"])
boiler = fb.add_asset(site.id, "Boiler 1", kind="boiler", serial="BX-100")
template = fb.add_template("Boiler room", ["valve: Safety valve works", "leaks: No leaks"])
inspection = fb.schedule(site.id, template.id, asset_id=boiler.id, scheduled="2026-03-02")
fb.answer(inspection.id, "valve", "yes")
finding = fb.add_finding(inspection.id, "Leak at the return pipe", severity="high")
fb.complete_inspection(inspection.id, on="2026-03-02")
fb.search("leak")                          # [SearchHit(kind="finding", id="f1", ...)]
fb.undo()                                  # "complete inspection"
fb.save()
```

Every change goes through a `Fieldbook` method (or a CLI command, which calls them) and is
one undo step; a method that fails changes nothing. Ids are a prefix and a number: sites
`s1`, assets `a1`, templates `t1`, inspections `i1`, findings `f1`, photos `p1`, inspectors
`u1`. A new record gets one past the highest number in its table. Lists come in id order
(by number: `s2` before `s10`).

## What's in it

**Sites** have a name, an address, a region, tags and notes. **Assets** belong to a site
and have a name, a kind and a serial number (unique, ignoring case, when given).

**Templates** are checklists: a name (unique, ignoring case) and questions. A question has
a key, a text and a kind: `yesno` (answered `yes`, `no` or `n/a`), `number`, `text` or
`choice` (one of its choices). `"valve: Safety valve works"` is a yes/no question.

**Inspections** are visits to a site, optionally to one asset at it, following a template,
assigned to an inspector (or, when none is named, to the `default_inspector` setting) and
scheduled for a date. They are `planned` until completed (`done`, with `completed_on`) or
`cancelled`; a done or cancelled inspection can be reopened. `fb.answer(id, key, value)`
and `fb.answer_all(id, {key: value})` record answers, also after completing; None or ""
clears one. An inspection's **score** is the share of its yes/no questions answered "yes"
among those answered yes or no, in percent, rounded half up (`n/a` and unanswered questions
don't count; None when there are none).

**Findings** are problems an inspection turned up: a title, a severity (`low`, `medium`,
`high`, `critical`), an optional due date, tags and notes. They carry their inspection's
site and asset. They are `open` until closed (`closed_on`), and can be reopened.
`fb.close_findings(site_id=..., severity=..., on=...)` closes every open finding that
matches, as one step. **Photos** record a picture taken for a finding (file name, caption,
size); the picture itself stays on the camera.

**Inspectors** have a name and an email address (unique, ignoring case). They are
deactivated, never removed; a deactivated inspector gets no new inspections.

**Removing** a site removes its assets and inspections, an asset its inspections, an
inspection its findings, a finding its photos. A template can't be removed while an
inspection uses it.

**Figures** fieldbook works out itself and keeps on the records: a site's
`open_findings` (how many of its findings are open) and `last_inspected` (the latest
`completed_on` of its done inspections), and an inspection's `score`.

**Tags** are lower case words on sites, assets and findings, kept sorted:
`fb.tag(id, "gas")`, `fb.untag(id, "gas")`, `fb.tagged("gas")` (ids of everything with
it), `fb.tag_counts()`, and `fb.retag([ids], add=[...], remove=[...])` for many records at
once (one step).

**Search** (`fb.search(text)`, `fieldbook search`) finds sites by name, address, region,
notes and tags; assets by name, kind, serial, tags and their site's name; findings by
title, notes, severity and tags. Every word must match; the last may be the start of a
word. Hits come sites first, then assets, then findings, each in id order.
`fb.open_findings(site_id=None, severity=None)` lists the ids of open findings.

**Schedule**: `fb.due(on=...)` lists planned inspections due by a date, `fb.overdue()` the
late ones, and `fieldbook digest` prints both per inspector.

**Import and export**: `fieldbook import sites FILE` reads sites from CSV (columns `id`,
`name`, `address`, `region`, `tags`, `notes`); `fieldbook import assets FILE` reads assets
(`id`, `site` (an id or a site's name), `name`, `kind`, `serial`, `tags`). Several values in
a cell are separated by `;`. A row with an `id` updates that record (non-empty cells replace
fields, tags are added); a row without one creates a record. An import is one step; a bad
row stops it with an error naming the line and nothing is imported. From Python:
`fieldbook.io.csv_import.import_sites(fb, text)` / `import_assets(fb, text)`, returning
the ids `created`, `updated` and `unchanged`. `fieldbook export sites|assets|findings`
writes CSV (`fieldbook.io.csv_export`), `fieldbook export site ID` everything about one
site as JSON (`fieldbook.io.json_export.site_document`), `fieldbook export calendar` the
planned inspections as iCalendar, and `fieldbook inspection report ID` prints an
inspection.

**Reports** (`fieldbook report ...`, or `fieldbook.reports`): `findings` (open findings by
severity, per site), `sites` (inspections per site, last inspected, average score),
`workload` (planned, overdue and done inspections per inspector) and `regions`.

**Undo**: `fb.undo()` / `fieldbook undo` undoes the last change, whatever it was; it can be
repeated, up to 50 changes back, and works across runs because the undo history is saved in
the data file. `fieldbook history` shows what it would undo. Undo raises `NothingToUndo`
when there is nothing left.

**Backups**: `fieldbook backup` saves a copy of the data in `backups/` next to the data
file (`fieldbook.store.backup.create_backup(fb.store, clock)`); `fieldbook restore FILE`
(`restore_backup(path, target)`) brings one back. A restored file starts with no undo
history.

**Settings** belong to the tablet, not to the records: `default_inspector`, `report_title`
and `home_region` (`fb.set_setting(key, value)`, `fieldbook settings KEY VALUE`). They are
saved in the data file but aren't undo steps. `fieldbook.toml` next to the data file can
set `undo_limit`, `pass_mark` and `overdue_grace_days`.

## The data file

One JSON document:

```json
{"format": "fieldbook", "version": 2,
 "tables": {"sites": {"s1": {...}}, "assets": {...}, "findings": {...}, ...},
 "settings": {...},
 "undo": [...]}
```

Files written by fieldbook 1.x (version 1, where findings sat inside their inspection, tags
were a comma-separated string and inspectors were names on each inspection) still open;
they are upgraded in memory and saved in the current format. `tests/data/v1.json` and
`tests/data/v2.json` are such files.

## Layout

| path                  | what                                                         |
|-----------------------|--------------------------------------------------------------|
| `fieldbook/book.py`   | `Fieldbook`, which wires everything together                 |
| `fieldbook/models.py` | the records                                                  |
| `fieldbook/services/` | the logic for each kind of record, tags, figures, undo       |
| `fieldbook/index/`    | the in-memory search and open-findings indexes               |
| `fieldbook/store/`    | the data file, upgrades of old files, backups                |
| `fieldbook/io/`       | CSV import and export, JSON export, calendar, printed report |
| `fieldbook/reports/`  | reports                                                      |
| `fieldbook/jobs/`     | checks and the digest                                        |
| `fieldbook/cli/`      | the command line                                             |

## Tests

`python -m pytest`

## Syncing between tablets (planned for 3.0)

Inspectors work offline, each on their own tablet, and bring their data together when they
are back in signal. In 3.0 every data file is a **replica**, and two replicas can be synced
so that both end up with the same records. These are the rules.

**Replica ids.** Every data file has a replica id: 1 to 12 lower case letters and digits,
starting with a letter (`main`, `tab2`). `fb.replica` returns it. A new file, or a file
written by fieldbook 2.x or earlier, gets the id it is opened with:
`Fieldbook.open(path, replica="tab2")`, `Fieldbook.memory(replica="tab2")`, on the command
line `--replica tab2` or else `$FIELDBOOK_REPLICA`; when none is given, it is `main`. A
file that already has a replica id keeps it: opening it with no replica id or the same one
is fine, opening it with a different one is a `SyncError` (`fieldbook.errors.SyncError`, a
`FieldbookError`). So is a replica id that doesn't fit the pattern.

`fb.clone(path, replica)` (CLI: `fieldbook clone NEW_FILE NAME`) writes a copy of the
synced data (records, stamps, deletions, counter) to a new data file that is replica
`replica`, and returns it opened. The clone starts with no undo history and no settings.
Cloning to a file that exists, or with the source's own replica id, is an error. Cloning
clears the source's undo history (the clone already holds those changes), so the CLI saves
the source too.

**The counter.** Every replica has a counter, `fb.counter`, which is 0 in a new file.
Every operation (one `Fieldbook` method call that changes something, one CLI command, one
import) that changes synced data adds exactly 1 to it, however many records and fields it
changes. An operation that changes no synced data leaves it alone: one that fails, one that
sets fields to the values they already have, one that only changes settings or figures.
Undo never changes the counter. For example: a new file is at 0; `add_site` makes it 1,
`tag` 2, renaming a site to the name it has keeps it at 2, an import of 30 rows makes it 3,
and removing a site with everything at it makes it 4.

**Stamps.** Each change an operation makes to a synced field is stamped with the counter
(after the operation added its 1) and the replica id. Creating a record stamps all its
synced fields. Stamps are ordered by counter and then by replica id as a plain string
comparison: (5, "tab2") is newer than (5, "tab1"), and (6, "tab1") is newer than both.

**What is synced.** Sites, assets, templates, inspections, findings, photos and
inspectors, with all their fields, except the figures fieldbook works out itself (a site's
`open_findings` and `last_inspected`, an inspection's `score`). Not synced at all: the
settings, the undo history, backups and the in-memory indexes. After every sync each
replica works its figures and indexes out again from the synced records.

**Syncing.** `sync(a, b)` (`from fieldbook import sync`; CLI: `fieldbook sync OTHER_FILE`)
merges two open replicas, both ways:

1. A record only one of them has is copied to the other, stamps and all.
2. A record either of them deleted is deleted on both. Deletes always win, whatever the
   stamps: a deleted record never comes back, and edits made to it elsewhere are dropped.
3. A record both have is merged field by field: each field takes the value with the newer
   stamp. Two kinds of field are merged in smaller pieces:
   - **Answers**: each question of an inspection is a field of its own, so answers to
     different questions on different tablets are all kept. Clearing an answer is a
     change like any other.
   - **Tags** are merged tag by tag. For every tag of a record, replicas keep the counter
     of its latest add and of its latest removal. After a sync the record has the tag if
     it was ever added and its latest add is at least as late as its latest removal,
     comparing counters only, so when an add and a removal have the same counter the tag
     stays. Tags stay sorted.
4. Then every record whose parent is gone is deleted on both, as removing the parent would
   have: an asset whose site is gone, an inspection whose site, asset or template is gone,
   a finding whose inspection is gone, a photo whose finding is gone. These deletions are
   part of the sync and don't change the counter.
5. Both counters become the larger of the two counters before the sync. The figures and
   indexes are worked out again, and both undo histories are cleared.

The result doesn't depend on which replica is `a`, and syncing again straight away
changes nothing (not even the counters). Syncing a replica with itself, or two replicas
with the same replica id, is a `SyncError` and changes nothing. `sync` changes both
replicas in memory only and returns `(changed_in_a, changed_in_b)`: how many records (all
tables together) the sync created, deleted or changed in each, where a change is a
different value of a synced field or a different set of tags (stamps alone don't count).
`fieldbook sync OTHER_FILE` saves both files; with `--json` it prints
`{"changed_here": N, "changed_there": M}`, here being the `--db` file. `fieldbook replica`
prints the replica id and counter (`{"replica": ..., "counter": ...}` with `--json`).

**Ids.** A record made by a replica gets an id ending in a dot and the replica id:
`s5.tab2`, `f12.main`. Its number is one past the highest number used in its table,
counting every id in the table and every deleted id, whatever their replica, so a replica
never hands out the same id twice. Ids from older files (`s4`) stay as they are. Everything
that takes an id takes both forms: every `Fieldbook` method, every CLI argument, the `id`
column of an import. Lists stay in id order: by number, then the id without a replica
first, then by replica id: `s1, s2, s3.main, s3.tab2, s10.main`.

**Undo** works as before on the operations made since the last sync (or clone): undoing
one puts its records back exactly as they were, with their stamps, tag counters and
deletions, so for syncing it is as if the operation never happened. Only the counter stays
where it is. Right after a sync, `undo` raises `NothingToUndo`.

**Old files.** Version 1 and 2 files open as replicas (with the replica id chosen as
above) at counter 0, with every field of every record stamped (0, that replica id), every
tag added at counter 0 and nothing deleted. Their undo history isn't kept. They are saved
as version 3. A version 3 file has `"version": 3` and `"replica": "<id>"` at its top
level; the rest of its layout is up to the implementation.

**Backups** keep everything syncing needs. A restored file is a new replica:
`restore_backup(path, target, replica)` (CLI: `fieldbook restore FILE --as NAME`) needs a
replica id other than the backup's own (else `SyncError`, and nothing is written). The
records, stamps, deletions and counter come back as they were in the backup, under the new
replica id, with no undo history. Backups made by 2.x restore too, as an old file opened
with the new replica id.
