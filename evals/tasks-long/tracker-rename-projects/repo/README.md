# taskforge

A small issue tracker for small teams: projects with keys, issues that move through a
workflow, comments, labels, milestones, a query language and saved filters, notification
mails, webhooks, CSV import and export, a JSON export, release notes, undo, backups and a
few reports. Everything lives in one JSON file.

```
python -m taskforge project add WEB Website --lead sam
python -m taskforge milestone add 1.0 --project WEB --due 2026-04-01
python -m taskforge issue add "Login times out" --project WEB --type bug --priority high --assignee sam
python -m taskforge issue status WEB-1 in_progress
python -m taskforge comment WEB-1 "Only on Safari" --author kim
python -m taskforge find project:WEB is:open login
python -m taskforge filter save mine assignee:sam is:open
python -m taskforge report summary
python -m taskforge undo
```

`--db PATH` picks the data file (default `$TASKFORGE_DB`, else `./taskforge.json`); `--json`
makes the commands that show things print JSON. `TASKFORGE_NOW` (e.g.
`2026-03-01T09:00:00Z`) fixes the clock: time starts there and moves on by one second per
reading, for scripts and tests. Errors print `error: ...` on stderr and exit with 1.

## From Python

```python
from taskforge import Tracker

tracker = Tracker.open("taskforge.json")          # or Tracker.memory()
tracker.add_project("WEB", "Website", lead="sam")
issue = tracker.add_issue("WEB", "Login times out", type="bug", priority="high",
                          assignee="sam", labels=["auth"], estimate=3)
tracker.transition(issue.id, "in_progress")
tracker.comment(issue.id, "Only on Safari", author="kim")
tracker.find("project:WEB is:open login")         # [Issue(id="WEB-1", ...)]
tracker.undo()                                    # "comment"
tracker.save()
```

Every change goes through a `Tracker` method (or a CLI command, which calls them) and is
one undo step. The public API is the `Tracker` methods, the records in `taskforge.models`
(`Project`, `Issue`, `Comment`, `Milestone`, `SavedFilter`, `Subscription`, each with
`to_dict()`), `taskforge.config.Settings`, and the functions named below in
`taskforge.reports`, `taskforge.io` and `taskforge.jobs`. Other attributes of `Tracker`
(its services and indexes) are internal.

## What's in it

**Projects** have a key (2-10 capital letters or digits, starting with a letter: `WEB`,
`API2`), a name, a description and a lead. A project can be archived: it stays, with its
issues, but takes no new issues or milestones, sends no mail, and leaves the default
listings and reports. `tracker.add_project(key, name, description="", lead="")`,
`project(key)`, `projects(include_archived=False)`, `update_project(key, name=...,
description=..., lead=...)`, `archive_project(key)`, `unarchive_project(key)`.

**Issues** belong to one project and are numbered per project: `WEB-1`, `WEB-2`... (a
number is only used again when undo takes back the issue that had it). An issue has a title, a type (`bug`, `task`, `story`), a priority
(`low`, `medium`, `high`, `urgent`), a description, an assignee, a reporter, labels, an
estimate in story points, a milestone of the same project, and watchers (the assignee,
the reporter and everyone who commented). `tracker.add_issue(project, title, type=...,
priority=..., description=..., assignee=..., reporter=..., labels=[...], estimate=...,
milestone_id=...)`, `issue(id)`, `list_issues(project=None, status=None, assignee=None,
open_only=False)`, `update_issue(id, ...)`, `assign(id, who)`, `label`/`unlabel`,
`watch`/`unwatch`. `Issue.project` is the project's key.

**The workflow**: statuses `todo`, `in_progress`, `review`, `done`, `closed`.
`todo -> in_progress -> review -> done`, `todo -> closed`, `in_progress -> todo`,
`review -> in_progress`, `done -> closed`, and `done`/`closed -> todo` to reopen.
`tracker.transition(id, status)` refuses any other move. `done` and `closed` are resolved;
the rest are open.

**Comments**: `tracker.comment(id, body, author="")`, `comments(id)`.

**Milestones** belong to one project: `tracker.add_milestone(project, name, due=None)`,
`milestones(project=None, include_closed=True)`, `milestone_issues(id)`,
`close_milestone(id)`. `Milestone.project` is the project's key.

**Finding issues**: `tracker.find(query)` / `taskforge find QUERY` takes words separated by
spaces. `field:value` is a condition, any other word is text to look for in the issue's
id, title, description, labels, comments and its project's name (every word must match;
the last may be the start of a word). Fields: `project`, `status`, `assignee` (`none` for
nobody), `reporter`, `label`, `priority`, `type`, `milestone` (name or id), `estimate`,
`created`, `updated` (dates) and `is` (`open`, `closed`, `unassigned`). Field names are
read in any case. `a,b` means either; a leading `-` negates (`-label:wontfix`) or excludes
a word; `priority`, `estimate`, `created` and `updated` also compare (`priority:>=high`,
`estimate:<=3`). Results come in id order: by project key, then number.

**Saved filters**: `tracker.save_filter(name, query, owner="")`, `saved_filter(name)`,
`saved_filters()`, `run_filter(name)`, `delete_filter(name)`; `taskforge filter ...`.

**Labels**: `tracker.label_counts()` / `taskforge labels`.

**Notification mails** are queued in the data file in the same step as the change:
issue created (to its assignee and reporter), assigned (to the new assignee), moved (to
its watchers), commented (to its watchers but the author), milestone closed (to the
project lead). `taskforge mail` lists them; `taskforge mail --send DIR` writes them out as
`.eml` files. `taskforge digest` (`taskforge.jobs.digest.send_digests(tracker)`) queues
one mail per person listing their open issues.

**Webhooks**: `tracker.subscribe(url, events=("*",), project=None, secret=None)` subscribes a
URL to some events, optionally only those of one project. The events are
`project.created`, `project.updated`, `project.archived`, `issue.created`,
`issue.updated`, `issue.assigned`, `issue.transitioned`, `comment.added`,
`milestone.created` and `milestone.closed`. Each change puts one message per interested
subscription in the outbox (`tracker.outbox()`), in the same step as the change;
`taskforge deliver` (`taskforge.jobs.dispatcher.deliver`) sends them, signed, with the
event name in an `X-Taskforge-Event` header, retrying with backoff. Payloads are in
`taskforge/payloads.py`.

**Import and export**: `taskforge import FILE [--project KEY]`
(`taskforge.io.csv_import.import_csv(tracker, path_or_text, default_project=None)`)
reads issues from CSV with the columns `id`, `project`, `title`, `type`, `status`,
`priority`, `assignee`, `reporter`, `labels` (`;` between them), `estimate`, `milestone`
and `description`, in any order and any case. It also reads these other names for
columns: `key` and `issue` for `id`, `summary` for `title`, `issue type` for `type`,
`owner` for `assignee`, `tags` for `labels`, `points` and `story points` for `estimate`,
`proj` and `project key` for `project`. A row with an id updates that issue; a row without
one files a new issue in its project, or in the default project. `taskforge export csv
[--project KEY]` (`taskforge.io.csv_export.csv_text(tracker, project=None)`) writes the
same columns; `taskforge export json KEY` (`taskforge.io.json_export.export_project(tracker,
key)`, also `tracker.export_project(key)`) writes everything about one project;
`taskforge export changelog MILESTONE` (`taskforge.io.changelog.changelog`) writes
release notes in Markdown.

**Reports** (`taskforge report ...`, or `taskforge.reports` from Python; each function
returns an object with `to_dict()`, and a `render_*` function gives the text):
`summary_report(tracker, project=None)` (issues per project and status),
`velocity_report(tracker, project=None, weeks=4)` (points done per week),
`burndown_report(tracker, milestone_id)`, `workload_report(tracker)` (open issues per
assignee and project) and `aging_report(tracker, project=None)`. `taskforge stale`
(`taskforge.jobs.stale.stale_issues(tracker, days=None, project=None)`) lists open issues
nobody touched for a while.

**Settings** come from `taskforge.toml` next to the data file (`undo_limit`,
`default_project`, `base_url`, `stale_days`); `TASKFORGE_PROJECT` in the environment
overrides `default_project`. The default project is used by `issue add` and `milestone
add` without `--project`, and by the importer for rows without a project.

**Undo**: `tracker.undo()` / `taskforge undo` undoes the last change, whatever it was; it can
be repeated, up to 50 changes back, and works across runs because the undo history is
saved in the data file. `taskforge history` shows what it would undo. Undo sends nothing;
queued mails and webhook messages stay queued.

**Backups**: `taskforge backup` saves a copy of the data file in `backups/` next to it;
`taskforge backups` lists them with what they hold; `taskforge restore FILE` brings one
back (the restored file starts with no undo history).

## The data file

One JSON document:

```json
{"format": "taskforge", "version": 2,
 "tables": {"projects": {"WEB": {...}}, "issues": {"WEB-1": {..., "project": "WEB"}}, ...},
 "undo": [...]}
```

Files written by taskforge 1.x (version 1) still open; they are upgraded in memory and
saved in the current format. `tests/data/` holds files written by earlier releases.

## Layout

| path                  | what                                                      |
|-----------------------|-----------------------------------------------------------|
| `taskforge/tracker.py`  | `Tracker`, which wires everything together              |
| `taskforge/models.py`   | the records                                             |
| `taskforge/services/`   | projects, issues, comments, milestones, filters, webhooks, undo |
| `taskforge/query.py`    | the query language                                      |
| `taskforge/index/`      | the in-memory search and label indexes                  |
| `taskforge/notify/`     | notification mails                                      |
| `taskforge/store/`      | the data file, upgrades of old files, backups           |
| `taskforge/io/`         | CSV import and export, JSON export, release notes       |
| `taskforge/reports/`    | reports                                                 |
| `taskforge/jobs/`       | webhook delivery, digests, stale issues, checks         |
| `taskforge/cli/`        | the command line                                        |

## Tests

`python -m pytest`

## Projects are now workspaces (3.0)

Our customers group issues by team, by client and by product, and "project" kept
confusing them. In 3.0 the thing taskforge called a *project* is called a *workspace*,
everywhere a person or a program sees it. Nothing else changes: keys (`WEB`), issue ids
(`WEB-12`) and behaviour stay as they are. Scripts, integrations and data written for 2.x
must keep working. These are the rules:

1. **Python API: new names, old ones still work.** Each name on the left gets the name on
   the right:

   | 2.x                                                        | 3.0                        |
   |------------------------------------------------------------|----------------------------|
   | class `Project` (in `taskforge` and `taskforge.models`)      | `Workspace`                |
   | `Tracker.add_project`, `.project`, `.projects`, `.update_project`, `.archive_project`, `.unarchive_project`, `.export_project` | `add_workspace`, `workspace`, `workspaces`, `update_workspace`, `archive_workspace`, `unarchive_workspace`, `export_workspace` |
   | attribute `.project` of `Issue`, `Milestone` and `Subscription` | `.workspace`             |
   | keyword argument `project=` of `Tracker.add_issue`, `.list_issues`, `.add_milestone`, `.milestones`, `.subscribe`, of `summary_report`, `velocity_report`, `aging_report`, `csv_text` and `stale_issues` | `workspace=` |
   | keyword argument `default_project=` of `import_csv`         | `default_workspace=`       |
   | function `taskforge.io.json_export.export_project`          | `export_workspace`         |

   The 2.x names keep working with the same arguments and give the same results:
   `taskforge.Project is taskforge.Workspace`, an old method returns what the new one
   returns, and the old attribute reads the same value as the new one. Each use of a 2.x
   name (a call of an old method or function, an old keyword argument, a read of an old
   attribute) emits one `DeprecationWarning` whose message names the 3.0 name. 3.0 names
   never warn, and importing `Project` doesn't warn either. Passing both `project=` and
   `workspace=` is a `TypeError`.

2. **JSON.** Every JSON key that says `project` says `workspace` instead (`by_project`
   becomes `by_workspace`), and the old keys are gone: the `to_dict()` of issues,
   milestones and subscriptions (`"workspace": "WEB"`), all `--json` output, the JSON
   export (`{"workspace": {...}, "milestones": [...], "issues": [...], ...}`), webhook
   payloads (`{"workspace": {...}}` for the workspace events, `"workspace": "WEB"` in
   issues and milestones) and the reports' `to_dict()` (`"workspace"` in the summary rows
   and the velocity, burndown and aging reports, `"by_workspace"` in the workload report).

3. **The data file** is written as version 3: the table `projects` is called
   `workspaces`, and the rows of `issues`, `milestones` and `subscriptions` have a
   `workspace` field instead of `project`. Version 1 and 2 files still open, and are saved
   as version 3 the next time they are saved. Upgrading an old file:
   - renames the table and the fields everywhere they occur, including the undo history
     (the table names of its changes and the rows saved in it), so that `undo` after
     opening an old file still undoes its changes, one by one, exactly;
   - rewrites the labels of the undo history by rule 8 (`update project` becomes
     `update workspace`);
   - rewrites saved filters (rule 5) and subscriptions' event names (rule 6);
   - leaves messages already in the outbox and mails already queued exactly as they were.

4. **Backups** made by 3.0 hold a version 3 file, and their header counts `workspaces`.
   Backups made by 2.x still restore, upgraded like old data files. `taskforge backups`
   shows `N workspaces` for every backup, old ones included.

5. **Queries and saved filters.** The query language takes the field `workspace`
   (`workspace:WEB`, `workspace:WEB,API`, `-workspace:API`). `project` still works as a
   field name and means exactly the same. Saved filters are stored in the new spelling:
   saving a filter (in any way) and upgrading an old file both replace the field name of
   every condition on `project` with `workspace`. A condition is a space-separated word
   whose field name (the part before its first `:`, after an optional leading `-`) is
   `project` in any case; only that field name changes, nothing else in the text:
   `-Project:web is:open` is stored as `-workspace:web is:open`, and `projectx` or
   `title-project:` words are left alone.

6. **Webhooks.** The workspace events are `workspace.created`, `workspace.updated` and
   `workspace.archived`; the `project.*` events are no longer sent. Subscribing to
   `project.created`, `project.updated` or `project.archived` (from Python or with
   `webhook add --event`) is still accepted and subscribes to the new name instead: a
   subscription's `events` lists only 3.0 names, each once, in the order given.
   Subscriptions in old files are upgraded the same way. Messages carry the new names
   (in the outbox and in the `X-Taskforge-Event` header).

7. **Command line.** `taskforge workspace add|list|show|edit|archive|unarchive` replaces
   `taskforge project ...`, and `--workspace KEY` replaces `--project KEY` everywhere it is
   taken (`issue add`, `issue list`, `milestone add`, `milestone list`, `report summary`,
   `report velocity`, `report aging`, `import`, `export csv`, `webhook add`, `stale`).
   The 2.x spellings still work exactly like the new ones (`--project=KEY` too), with the
   same output on stdout and the same exit code, and each one used prints a line on
   stderr, once per run:

       taskforge: "project" is deprecated, use "workspace"
       taskforge: "--project" is deprecated, use "--workspace"

8. **Text.** Everything taskforge prints or writes for people says workspace: command
   output and error messages, the text of the reports, notification mails and digests,
   release notes, the backup listing and the undo labels. In all of it, `project` becomes
   `workspace`, `Project` becomes `Workspace` and `projects` becomes `workspaces`, also
   inside longer words such as `--project` or `default_project`; nothing else in the text
   changes (apart from the padding of table columns). So `Added project WEB Website` becomes `Added workspace WEB Website`, and
   `No project 'XYZ'.` becomes `No workspace 'XYZ'.`. Text people typed (titles, names,
   comments) is never changed, nor are queued mails from old files (rule 3), the stderr
   lines of rule 7, or the `--help` texts (word them as you like).

9. **CSV.** `export csv` writes the column `workspace` instead of `project`. The importer
   reads `workspace`; `project`, `proj` and `project key` still name the same column.

10. **Settings.** The setting is `default_workspace` in `taskforge.toml` and
    `TASKFORGE_WORKSPACE` in the environment. `default_project` and `TASKFORGE_PROJECT`
    still work. When more than one is set, the first set in this order wins:
    `TASKFORGE_WORKSPACE`, `TASKFORGE_PROJECT`, `default_workspace`, `default_project`.
