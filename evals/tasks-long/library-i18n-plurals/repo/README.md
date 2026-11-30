# shelfwise

Lending for a small public library with a few branches: the catalogue and its copies,
members and their cards, loans with renewals, a holds queue, copies travelling between
branches, blocks for late returns, notices to members, reports, CSV import and export,
undo and backups. Everything lives in one JSON file.

```
python -m shelfwise branch add MAIN "Main Library"
python -m shelfwise title add Middlemarch --author "George Eliot" --isbn 9780141439549
python -m shelfwise copy add t1 --branch MAIN
python -m shelfwise member add "Ada Lovelace" --card 100001 --email ada@example.org
python -m shelfwise checkout MAIN-0001 100001
python -m shelfwise hold place t1 m2 --pickup EAST
python -m shelfwise checkin MAIN-0001 --branch MAIN
python -m shelfwise daily && python -m shelfwise deliver outbox/
python -m shelfwise report overdue
python -m shelfwise undo
```

`--db PATH` picks the data file (default `$SHELFWISE_DB`, else `./library.json`); `--json`
makes the commands that show things print JSON. `SHELFWISE_TODAY` (e.g. `2026-03-02`) fixes
the date, for scripts and tests. Errors print as `error: ...` on stderr with exit code 1;
mistakes in the command line itself are argparse's (exit code 2).

## From Python

```python
from shelfwise import FixedClock, Library

lib = Library.open("library.json")            # or Library.memory(clock=FixedClock("2026-03-02"))
lib.add_branch("MAIN", "Main Library")
title = lib.add_title("Middlemarch", author="George Eliot", year=1871)
copy = lib.add_copy(title.id, "MAIN")
ada = lib.add_member("Ada Lovelace", "100001", "ada@example.org", "MAIN")
loan = lib.checkout(copy.barcode, ada.id)
lib.renew(copy.barcode)
result = lib.checkin(copy.barcode, "MAIN")   # .days_late, .blocked_until, .route
lib.place_hold(title.id, "100002", "MAIN")
lib.undo()                                    # "place_hold"
lib.save()
```

Every change goes through a `Library` method (or a CLI command, which calls them) and is
one undo step. Ids are a prefix and a number: branches `b1`, titles `t1`, copies `c1`,
members `m1`, loans `l1`, holds `h1`, transfers `x1`, notices `n1`. Commands take a branch
by code or id, a copy by barcode, and a member by id or card number.

## What's in it

**Branches** have a code (`MAIN`) and a name. A closed branch lends nothing and takes no
holds for pickup.

**Titles and copies**: a title has a title, author, ISBN (checked, unique), year and
subjects; a copy has a barcode (`MAIN-0001`, made from its home branch unless given), a
home branch, the branch it is at, and a status: `available` (on the shelf), `on_loan`,
`in_transit`, `on_hold_shelf`, `lost` or `withdrawn`.

**Members** have a name, a card number (6 to 14 digits), an email address, a home
branch, and possibly a block. A member who leaves must have returned everything.

**Loans** run for `loan_days` (21) and can be renewed `max_renewals` times (2), each time
for another `loan_days` from the later of today and the due date, unless the card is
blocked or other members are waiting for the title. A member may have `max_loans` (8)
loans. Returning an item late blocks the card for a day per day late (at most 30 days),
counted from the return.

**Holds** queue for a title in the order they were placed. A freed copy (returned, or
released by a cancelled or expired hold, or arriving at a branch) goes to the first
waiting hold: onto the hold shelf if it's at that hold's pickup branch, otherwise on a
transfer there. A copy nobody waits for goes home, or onto the shelf if it is home.
Placing a hold when a copy is on the shelf somewhere fills it straight away. A ready hold
waits `hold_shelf_days` (7). A member may have `max_holds` (5) holds.

**Notices** are written when a member is welcomed, when a hold is ready or expires, and
when a card is blocked; `shelfwise daily` writes due-soon notices (one per member, for
loans due within `due_soon_days`) and overdue notices (one per loan), and expires holds
nobody collected. `shelfwise deliver FOLDER` turns unsent notices into message files for
the mail relay. A notice's text is fixed when it is written. Notices are not undone.

**Search** (`lib.search(text)`, `shelfwise search`) finds titles by the words of their
title, author and subjects, or by ISBN; every word must match, the last may be the start
of a word, accents don't matter.

**Reports** (`shelfwise report ...`, or `shelfwise.reports` from Python): `circulation`
(checkouts, returns and holds per branch over a period), `overdue` (on a day), `popular`
(most borrowed over a period) and `holds` (the queue per title). Each has a data function
(`circulation(lib, start, end)`, `overdue(lib, on)`, `popular(lib, start, end, limit)`,
`holds_queue(lib)`) and a `render_*` text form.

**Import and export**: `shelfwise import titles|members FILE` reads CSV (see
`shelfwise/io/csv_import.py` for the columns); rows that can't be used are skipped and
listed with their line numbers. `shelfwise export titles|members|loans` writes CSV, and
`shelfwise export member ID` writes everything about one member as JSON.

**Undo**: `lib.undo()` / `shelfwise undo` undoes the last change, up to 50 back, across
runs (the history is saved in the data file). `shelfwise history` lists what it would
undo.

**Backups**: `shelfwise backup` copies the data file into `backups/` next to it;
`shelfwise restore FILE` brings one back (of any version this release reads), without undo
history.

**Policy**: `shelfwise policy show` and `shelfwise policy set NAME VALUE` (`loan_days`,
`max_renewals`, `max_loans`, `max_holds`, `hold_shelf_days`, `due_soon_days`,
`block_days_per_day_late`, `max_block_days`); `shelfwise library rename NAME`.

## The data file

```json
{"format": "shelfwise", "version": 2,
 "tables": {"settings": {"library": {...}}, "branches": {...}, "titles": {...}, ...},
 "history": [...]}
```

Files written by shelfwise 0.x (version 1) still open; they are upgraded in memory and
saved in the current format. `tests/data/` holds old files that must keep opening.

## Layout

| path                    | what                                                        |
|-------------------------|-------------------------------------------------------------|
| `shelfwise/library.py`  | `Library`, which wires everything together                  |
| `shelfwise/services/`   | branches, catalogue, members, loans, holds, transfers, notices, undo history |
| `shelfwise/notices/`    | notice texts, message files                                 |
| `shelfwise/index/`      | the in-memory search index                                  |
| `shelfwise/storage/`    | the data file, upgrades of old files, backups               |
| `shelfwise/io/`         | CSV import and export, JSON export                          |
| `shelfwise/reports/`    | reports                                                     |
| `shelfwise/jobs/`       | the daily run, delivery                                     |
| `shelfwise/cli/`        | the command line                                            |
| `shelfwise/locales/`    | message catalogues from the translators (see below)         |

## Tests

`python -m pytest`

## Languages

Our members speak German, Polish and French as well as English, and so do some of the
staff. The translators have delivered message catalogues for all four languages in
`shelfwise/locales/` (`en.json`, `de.json`, `pl.json`, `fr.json`), but nothing uses them
yet: every message is still a hard-coded English string. Release 2.5 speaks the reader's
language. These are the rules.

### The catalogues

1. A catalogue is a JSON object mapping a **message id** (`"checkout.done"`) to an entry.
   A plain entry is a template string. A **plural entry** is an object mapping plural
   categories (`"one"`, `"few"`, `"many"`, `"other"`) to templates; which one is used is
   decided by the message's `count` parameter (rule 3).
2. Templates have `{name}` placeholders, filled the way `str.format` fills them, with
   these values: a `datetime.date` is written with the language's date format (rule 4);
   anything else as `str()` gives it (numbers as plain digits, no separators). Where a
   parameter is itself a message (an error inside `cli.error`, the reason inside
   `import.skipped_line`, an operation name inside `undo.done`), the inner message is
   rendered in the same language first.
3. **Plural categories**, for a whole number `n` (the `count` parameter):
   - `en` and `de`: `one` if n is 1, otherwise `other`.
   - `fr`: `one` if n is 0 or 1, otherwise `other`. So French says "0 jour", English
     "0 days".
   - `pl`: `one` if n is 1; `few` if n % 10 is 2, 3 or 4 and n % 100 is not 12, 13 or 14;
     `many` otherwise. So 1 → one; 2, 3, 4, 22, 23, 24, 102 → few; 0, 5, 11, 12, 13, 14,
     21, 25, 112 → many.
4. **Dates**: each catalogue has a `format.date` entry, a `strftime` pattern:
   `%Y-%m-%d` in English (2026-03-14), `%d.%m.%Y` in German and Polish (14.03.2026),
   `%d/%m/%Y` in French (14/03/2026). Every date in text meant for people is written
   this way: in messages, in lists, in report tables, in notices.
5. **Fallbacks**: a message id that a catalogue doesn't have is taken from `en.json` (the
   translators haven't finished: French has no `report.holds.*`, Polish no
   `export.wrote`); its plural form is then chosen by the English rules, and dates in it
   are still written in the language asked for. A plural entry that lacks the category a
   count needs uses its `other` form (Polish `hold.ahead` has no `many`).
6. Use the catalogues as they are: don't change existing entries. Every message the
   program shows already has an id; the id names where it is used (`checkin.late`,
   `report.overdue.loans`, `notice.overdue.body`...). English output stays as it is today,
   except that singular counts now read properly ("1 day", not "1 days").

`shelfwise/i18n.py` is where this lives, with at least:

```python
from shelfwise.i18n import LANGUAGES, plural_category, message, format_date
LANGUAGES                                   # ("en", "de", "pl", "fr")
plural_category("pl", 22)                   # "few"
message("de", "renew.left", count=1)        # "Noch 1 Verlängerung möglich."
format_date("fr", date(2026, 3, 14))        # "14/03/2026"
```

### Which language

7. Languages are given by their codes: `en`, `de`, `pl`, `fr`, exactly (lower case).
   Anything else, wherever a language is set (the `--lang` option, `SHELFWISE_LANG`, a
   member's language, the library's default, an import row), is refused with
   `InvalidValue` (`error.bad_language`); on the command line that is an error and a
   non-zero exit status.
8. **The library has a default language**, `en` unless changed:
   `lib.default_language`, `lib.set_default_language("de")` (one undo step, operation
   code `set_language`), `shelfwise library language CODE` (prints
   `library.language_set`), and `shelfwise library show` prints the name and then
   `library.language_line`.
9. **Members may have a preferred language**, for their notices: `Member.language` is a
   code or `None` (no preference). `lib.add_member(..., language="pl")`;
   `lib.update_member(ref, language="fr")` sets it and `language=""` clears it
   (`language=None`, the default, leaves it alone, like the other fields). On the command
   line: `member add ... --language CODE`, `member edit REF --language CODE`, and
   `member edit REF --language default` to clear it. `member show` adds a line
   `member.language` after the home branch when a member has one.
10. **The command line speaks one language per run**, decided once when it starts, before
    the command runs: `--lang CODE` if given; else `$SHELFWISE_LANG` if set and not
    empty; else the library's default language from the data file; else `en` (when the
    data file can't be opened, so its default isn't known). Everything the command prints
    in text mode is in that language, errors included: `cli.error` with the error's
    message inside. A command that changes the default language (or restores a backup)
    still finishes in the language it started with.
11. **Notices are written in the member's language**, or the library's default language
    if they have none, as both are at the moment the notice is written, whatever language
    the command that caused it runs in. The CLI's `--lang` and `$SHELFWISE_LANG` never
    affect notices. A notice keeps its text; changing languages later doesn't rewrite it.
    `Notice.language` records the code it was written in.

### What is translated

12. **Command output** in text mode: every message and every word comes from the
    catalogue: confirmations, lists' words and flags (`branch.closed_flag`,
    `member.blocked_flag`), copy and hold statuses (`status.copy.<status>`,
    `status.hold.<status>`), the lines of `member show`, `title show`, `copy show`,
    `loans`, `holds`, `notices`, `history`, `stats`, `restore` and `import`, and the names
    of operations in `undo` and `history` (`op.<code>`, the code being the one
    `lib.undo()` returns). Lines made only of data (`title list`, `branch list`, `policy
    show`, `backups`) have no words to translate; layout (indentation, column padding) is
    the code's, as today.
13. **Errors**: every error shelfwise raises carries its message id and parameters, so the
    CLI can print it in its language. `str(exc)` of an error stays its English text, as
    today. This includes errors raised deep inside services, storage, backups and imports.
14. **Reports**: headings, column headings, the total row's label, cell texts such as
    `report.overdue.days`, summary lines and "nothing to show" lines. From Python,
    `render_circulation(report, language="en")` and likewise `render_overdue`,
    `render_popular` and `render_holds` take the language as an optional second argument
    (default English); the CLI passes its own.
15. **Imports**: the import report (`import.added`, `import.updated`, `import.skipped`,
    then one `import.skipped_line` per skipped row, indented by two spaces as today) with
    each reason in the CLI's language. `ImportResult.skipped` still lists
    `(line, reason)` pairs; `str(reason)` is the English text. The members import reads an
    optional `language` column: a code, or empty for none; for a known card an empty cell
    leaves the member's language as it is; a bad code skips the row like any other bad
    value. New members get their welcome notice in their language.
16. **Notices**: subject `notice.<kind>.subject`; body made of `notice.greeting`,
    `notice.<kind>.body`, for due-soon notices the item lines (`notice.item_due`, one per
    line) and `notice.signoff`, joined by a blank line, as today. The counts are: the
    library's `max_loans` for `welcome`, the number of items for `due_soon`, the days
    overdue for `overdue`, the days late for `blocked`.

**Not translated**: `--json` output (keys and values, dates as ISO), CSV exports (column
names and values), the JSON member export, the data file, the headers of delivered
message files (`To:`, `Subject:`, `Date:`, the date in ISO form), argparse's own usage,
help and error messages, and data: names, titles, codes, barcodes, ids, card numbers,
email addresses, file names, policy setting names and values.

### Storage

17. The data file is written as **version 3**: the settings row gains `"language"`, each
    member `"language"` (a code or `null`), each notice `"language"`. Version 1 and 2 files
    still open: the library's default becomes `en`, members get no language, and old
    notices count as written in `en` (they were). Backups of any version restore, upgraded
    the same way. CSV exports of members gain a last column, `language` (empty for none),
    and the JSON member export includes the member's and each notice's `language`.
