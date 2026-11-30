# mailroom

Newsletters for small teams: accounts on plans, mailing lists with double opt-in,
subscribers, segments, templates, campaigns (drafted, scheduled, sent), test sends,
autoresponders, bounces and unsubscribes, a public signup form, a JSON API, CSV import and
export, reports, undo and backups. One installation can host several accounts, and
everything lives in one JSON file.

```
python -m mailroom account add "Acme Coffee" --plan starter --email owner@acme.example
python -m mailroom list add Newsletter --double-opt-in --from-email news@acme.example
python -m mailroom sub add l1 ada@example.com --name Ada --tag vip
python -m mailroom import l1 people.csv
python -m mailroom campaign add l1 --subject "Hello {{ name|default:\"there\" }}" --body "..."
python -m mailroom campaign test c1 me@acme.example
python -m mailroom campaign send c1
python -m mailroom campaign schedule c2 2026-03-10T08:00
python -m mailroom run
python -m mailroom report account
```

`--db PATH` picks the data file (default `$MAILROOM_DB`, else `./mailroom.json`);
`--json` makes the commands that show things print JSON; `--account ID` picks the account
(default `$MAILROOM_ACCOUNT`, else the first account in the file). `MAILROOM_NOW` (e.g.
`2026-03-01T09:00:00Z`) freezes the clock at that moment for the whole run, for scripts
and tests. Errors print as `error: ...` on stderr and exit with code 1 (argparse's own
usage errors exit 2).

## From Python

```python
from mailroom import FixedClock, Mailroom

room = Mailroom.open("mailroom.json")  # or Mailroom.memory(clock=FixedClock(...))
acme = room.add_account("Acme Coffee", plan="starter")
news = room.add_list(acme.id, "Newsletter", double_opt_in=True)
ada = room.subscribe(news.id, "ada@example.com", name="Ada", tags=["vip"])
room.confirm(ada.id)
campaign = room.add_campaign(news.id, subject="Hello {{ name }}", body="...")
room.send_test(campaign.id, ["me@acme.example"])
room.send(campaign.id)
room.undo()  # "send campaign"
room.save()
```

Every change goes through a `Mailroom` method (or the CLI, the API, the signup form or the
importer, which call into it) and is one undo step. Ids are a prefix and a number:
accounts `a1`, API keys `k1`, lists `l1`, subscribers `s1`, segments `g1`, templates `t1`,
campaigns `c1`, autoresponders `r1`, autoresponder queue entries `q1`, messages `m1`,
notices `n1`. `FixedClock` is a clock that only moves when told (`set`, `advance`).

## What's in it

**Accounts** have a name, an owner's address and a plan: `free`, `starter` or `pro`.
`mailroom/plans.py` lists what each plan advertises (subscribers, messages a month, API
requests a minute); `room.limits(account_id)` returns those numbers. Nothing enforces them
yet. `room.change_plan(account_id, plan)` moves an account to another plan. Each account
has API keys (`room.add_key`), which can be revoked.

**Lists** belong to an account. A list with double opt-in sends each new subscriber a
confirmation email and keeps them `pending` until they follow its link.

**Subscribers** belong to one list; the same address on two lists is two subscribers.
Addresses are compared ignoring case. A subscriber has a name, custom fields, tags, a
source (`api`, `cli`, `form`, `import`, `copy`) and a status: `pending`, `active`,
`unsubscribed` or `bounced`. `room.subscribe(list_id, email, ...)` adds one (an address
already on the list, in any status, is a `Duplicate` error); `room.subscribe_many` adds
several in one step. `room.confirm(id)` (or `confirm_link(token)`) makes a pending
subscriber active; confirming someone already active does nothing. `room.unsubscribe(id)`,
`room.resubscribe(id)` (an unsubscribed or bounced subscriber becomes active again) and
`room.delete_subscriber(id)` (forgets them) do what they say.
`room.copy_subscribers(source, target, segment_id=None)` copies a list's active
subscribers (or a segment's) onto another list of the same account, as active subscribers
with the source `copy`; addresses the target already has, in any status, are left alone.

**Segments** pick part of a list by rules such as `tag=vip`, `field:city=Berlin`,
`email~@gmail.com` or `joined>=2026-01-01` (see `services/segments.py`).

**Templates** have a subject and a body with placeholders: `{{ name }}`, `{{ email }}`,
`{{ field.city }}`, `{{ list }}`, `{{ unsubscribe_url }}`, with `|default:"..."`,
`|upper` and `|lower`.

**Campaigns** go to a list's active subscribers (those in the campaign's segment, if it
has one). `room.send(id)` sends a draft or scheduled campaign now: one message per
recipient goes into the outbox and the campaign becomes `sent`. `room.send_test(id,
addresses)` sends it to a few addresses (repeats dropped, ignoring case) with "[Test] " in
front of the subject; the campaign doesn't change. `room.resend(id)` sends a sent
campaign to the subscribers who are now in its audience but didn't get it yet.
`room.schedule(id, at)` schedules it for the job runner. A send reads the clock once, so
all the messages one send queues have the same `queued_at`.

**Autoresponders** send a template to each subscriber who becomes active on a list (added
to a list without double opt-in, signing up through the form, or confirming), some
minutes later. Imported and copied subscribers get none. Each one puts an entry in the
queue, due at the time they became active plus the delay.

**The job runner** (`mailroom run`, `mailroom.jobs.run_jobs(room)`) reads the clock once,
then sends each scheduled campaign whose time has come, in order of scheduled time then
campaign id, each as its own undo step, and then the due autoresponder messages, in order
of due time then queue id, all together as one undo step. An autoresponder entry whose
subscriber is no longer active when it falls due is skipped. It returns a `JobReport`
(`campaigns_sent`: campaign ids; `autoresponders_sent`: message ids).

**The outbox** holds every message mailroom has queued: kind `campaign`, `test`,
`autoresponder` or `confirmation` (the double opt-in email). `mailroom deliver` hands the
queued ones to the transport and marks them delivered; `mailroom prune --days N` deletes
delivered and bounced messages queued more than N days ago.

**Bounces**: `room.bounce(address, hard=True)` marks the latest message to that address
bounced; a hard bounce makes that address's subscribers in the account `bounced`, soft
ones do after three in a row. A campaign with a high bounce rate gets a `bounce.alert`
notice.

**Notices** are things the account owner should hear about, kept in the data file:
`room.notices_of(account_id, kind=None)` (CLI `mailroom notices`). Each is a `Notice` with
`kind`, `at` and `data`. Kinds today: `campaign.sent`, `campaign.resent`,
`import.finished` and `bounce.alert`. Posting one also publishes a `notice.posted` event
on `room.bus`.

**The signup form** (`mailroom.forms.submit(room, list_id, form)`, the API's
`POST /forms/{list_id}`, or `mailroom form LIST EMAIL` to try it) takes a dict with
`email`, `name`, `field_<name>` values and a honeypot `website`. It never raises for what
a visitor typed; it returns a `FormResult(ok, code, message, subscriber_id)` whose code is
`subscribed`, `confirm` (pending, on a double opt-in list), `already` (pending or active
already; nothing changes) or `invalid`. Someone who had unsubscribed or bounced comes
back (active, or pending on a double opt-in list). `mailroom form` prints the message, or
fails with the message as an error when the result isn't ok.

**The API** (`mailroom.api.Api(room).handle(request)`) takes and returns dicts:
`{"method", "path", "headers", "body"}` in, `{"status", "headers", "body"}` out. Every route
but the form needs `Authorization: Bearer <key>`. Routes: `GET /account`, `GET|POST
/lists`, `GET /lists/{id}`, `GET|POST /lists/{id}/subscribers` (POST takes one subscriber,
or `{"subscribers": [...]}` for several in one step), `POST /lists/{id}/copy`,
`GET|PATCH|DELETE /subscribers/{id}` (DELETE unsubscribes),
`POST /subscribers/{id}/resubscribe`, `POST /subscribers/{id}/confirm`, `GET|POST
/campaigns`, `GET /campaigns/{id}`, `POST /campaigns/{id}/send|test|schedule|resend`,
`GET /campaigns/{id}/report`, `POST /bounces`, `POST /forms/{list_id}`. Errors come back
as `{"error": code, "message": text}` with status 400, 401, 404 (also for another
account's records), 405 or 409 (duplicate). The form route answers with the FormResult
(status 200, or 400 when it isn't ok). After a successful change the data file is saved.

**Import and export**: `mailroom import LIST FILE` reads CSV with the columns `email`,
`name`, `tags` (separated by `;`) and `field:<name>`. A row whose address is already on
the list (any status) updates that subscriber and counts as updated; other rows add
active subscribers with the source `import` (no confirmation email, no autoresponders); an
address repeated in the file updates the subscriber its first row added; rows without a
valid address are skipped with their line number. The file is one undo step and posts an
`import.finished` notice. `mailroom export LIST` writes CSV (or `--format json`).

**Reports** (`mailroom report ...`, or `mailroom.reports`): `account` (plan and limits,
lists, subscribers by status, campaigns by status, outbox messages by month and kind),
`campaign ID` (recipients, delivered, bounced, unsubscribed) and `list ID` (joined and
left per month). Each is a function returning a dict, plus a `render_*` text form.

**Undo**: `room.undo()` / `mailroom undo` undoes the last change, up to 50 back, across
runs (the history is saved in the data file). A change that fails halfway leaves nothing
behind. The outbox and the notices are not part of undo: a queued message stays queued.

**Backups**: `mailroom backup` saves a copy of the data file in `backups/` next to it;
`mailroom restore FILE` brings one back (with an empty undo history).

## The data file

```json
{"format": "mailroom", "version": 2,
 "tables": {"accounts": {"a1": {...}}, "lists": {...}, "subscribers": {...}, ...},
 "undo": [...]}
```

Files written by mailroom 0.x (version 1: one account, subscribers kept inside their
list) still open; they are upgraded in memory and saved in the current format.
`tests/data/mailroom-v1.json` is one, `tests/data/mailroom-v2.json` a current one.

## Layout

| path                 | what                                                          |
|----------------------|---------------------------------------------------------------|
| `mailroom/room.py`   | `Mailroom`, which wires everything together                   |
| `mailroom/models.py` | the records                                                   |
| `mailroom/services/` | accounts, lists, subscribers, campaigns, the sender, undo...  |
| `mailroom/forms.py`  | the signup form                                               |
| `mailroom/api/`      | the JSON API                                                  |
| `mailroom/store/`    | the data file, upgrades of old files, backups                 |
| `mailroom/io/`       | CSV import and export, JSON export                            |
| `mailroom/jobs/`     | the job runner, delivery and pruning                          |
| `mailroom/reports/`  | reports                                                       |
| `mailroom/cli/`      | the command line                                              |

## Tests

`python -m pytest`

## Plan limits

The plans' limits have only ever been advertised. From 2.5 mailroom enforces them, on
every path: the Python API, the CLI, the JSON API, the signup form, the importer and the
job runner. These are the rules.

**1. Limits.** `room.limits(account_id)` returns `{"subscribers": ..., "messages": ...,
"api_per_minute": ...}`: the plan's numbers, except where the account has an override.
`None` means no limit. `room.set_limit(account_id, name, value)` (CLI:
`mailroom account limit NAME VALUE`, where VALUE is a whole number or `plan`) overrides one
limit for one account; `None` (`plan` on the CLI) goes back to the plan's number. An
unknown name or a negative number is `Invalid`. Overrides stay when the plan changes.
Plan changes and overrides apply from the next operation or request on. Everything that
shows an account's limits shows these: `room.limits`, `GET /account`,
`mailroom account show` and the account report's `limits`.

**2. Subscribers.** An account's subscriber count is the number of its subscribers, on all
its lists, whose status is `pending` or `active` (one address on two lists counts twice).
An operation that would make the count larger than the `subscribers` limit is refused
whole: it raises `QuotaExceeded` and changes nothing at all. Reaching the limit exactly is
fine. The operations that can raise the count are: `subscribe` and `subscribe_many` (and
`POST /lists/{id}/subscribers`, `mailroom sub add`), the signup form (a new address, or
someone coming back), an import (its new addresses), `copy_subscribers`, and `resubscribe`.
The number an operation *requests* is how many subscribers it would add: for an import,
the addresses it would add, an address repeated in the file counting once; rows that
update a subscriber who is already on the list request nothing. An operation that adds
nobody is never refused. Confirming (pending to active) doesn't change the count and is
never refused. Unsubscribing, bouncing and deleting lower the count at once. Undo is never
refused; if it leaves the count above the limit, operations that add are refused until it
is below again.

**3. Messages.** Every message mailroom puts in the outbox counts one against its account's
month, except confirmation emails, which never count and are never refused. So a campaign
send counts one per recipient, a test send one per address it sends to, a resend one per
new recipient, and each autoresponder message one. A message counts in the UTC calendar
month of its `queued_at`; each month starts again at zero. Delivering, bouncing, pruning
the outbox and undo never change the count. An operation that would take the month's
count above the `messages` limit is refused whole with `QuotaExceeded`: a campaign send
that doesn't fit queues nothing and the campaign stays as it was (draft or scheduled), a
test send or a resend that doesn't fit queues nothing. It *requests* the number of
messages it would queue; one that would queue none is never refused.

**4. The job runner.** A due scheduled campaign that doesn't fit is not sent: it stays
scheduled, the runner posts a `quota.exceeded` notice with the data `{"limit":
"messages", "used": ..., "allowed": ..., "requested": ..., "campaign": "<id>"}` (the same
numbers `QuotaExceeded` would carry), and goes on with the next due campaign, which may
still fit. It is tried again on every run, and every refused try posts such a notice.
Autoresponder messages are the exception to "refused whole": the runner sends the due
ones in its usual order as long as each still fits its account's limit; the first one of
an account that doesn't fit, and every due one of that account after it, stays waiting
(not skipped) for a later run, such as the next month. One account's limit never holds
back another account's messages. `JobReport` gets two more fields: `campaigns_held`, the ids of the campaigns
refused in this run, in the order tried, and `autoresponders_waiting`, the number of due
entries still waiting after the run. `mailroom run --json` prints them too, under those
names.

**5. Warnings.** When an operation takes a count from below 80% of its limit to 80% or more
(that is, `used * 5 >= allowed * 4`), mailroom posts one notice of kind `quota.warning`,
with the data `{"limit": "subscribers" or "messages", "used": <the count right after the
operation>, "allowed": <the limit>, "period": <"YYYY-MM" for messages, None for
subscribers>}`. Only crossing upwards posts one: an operation that starts at 80% or more
posts nothing, nor does changing a limit or a plan. So messages warn at most once a month,
and subscribers again only after the count has fallen below 80% and climbed back. A limit
of None never warns, and a refused operation posts nothing. For these rules an operation
is one call: one `subscribe`, `subscribe_many`, form post, import, copy, resubscribe,
campaign send, test send or resend; in the job runner each scheduled campaign is one
operation, and all the autoresponder messages it sends in one run together are one more.

**6. Errors.** `mailroom.errors.QuotaExceeded` is a `MailroomError` with the attributes
`limit` (`"subscribers"` or `"messages"`), `used` (the count before the operation),
`allowed` (the limit) and `requested`, and the message
`"<limit> quota exceeded: <used> of <allowed> used, <requested> more requested"`. The CLI
prints it as any other error (exit code 1). The API answers 403 with the body
`{"error": "quota_exceeded", "message": ..., "limit": ..., "used": ..., "allowed": ...,
"requested": ...}`. The signup form doesn't raise: it returns a FormResult with
`ok=False`, code `quota_exceeded` and the message "This list can't take new subscribers
right now."; the API's form route answers it with status 403, and `mailroom form` fails
with it.

**7. The API rate limit.** Each API key may make at most `api_per_minute` requests in each
calendar minute (UTC, from hh:mm:00 to hh:mm:59), judged by the clock read once at the
start of the request. Every request to one of the routes above with a valid key counts,
whatever its outcome (a 400, 404 or 403 counts too), except requests the rate limit
itself refuses. Requests without a valid key (401) and the public form route neither
count nor are ever limited. Keys are counted separately, even within one account, and
each request is judged by the account's limit at that moment. A request over the limit does nothing and is answered with status
429, the header `Retry-After` and the body `{"error": "rate_limited", "message": ...,
"retry_after": S}`, where S is the number of seconds until the next minute starts: 60
minus the seconds of the request time (a request at 09:00:42 gets 18, one at 09:00:00 gets
60), an int in the body and its decimal string in the header. The counts live in the `Api`
object and are not saved. A limit of None never refuses; 0 refuses every request.

**8. Usage.** `room.usage(account_id)` returns

```python
{
    "account": "a1",
    "plan": "free",
    "period": "2026-03",
    "subscribers": {"used": 12, "allowed": 250},
    "messages": {"used": 40, "allowed": 1000},
    "api_per_minute": {"allowed": 30},
}
```

where `period` is the current UTC month and `messages.used` that month's count. The same
dict is the body of `GET /usage` (status 200) and the `usage` entry of the account report,
and `mailroom usage --json` prints it. `mailroom usage` prints it as text:

```
period          2026-03
subscribers     12 of 250
messages        40 of 1,000
api per minute  30
```

(`unlimited` where there is no limit).

**9. Storage.** The message counts are kept in the data file, which becomes version 3.
Saving and reopening keeps them; a backup holds them and a restore brings them back as
they were when the backup was made. Version 1 and 2 files and backups still open, with the
counts rebuilt from their outbox: every message in it except confirmations counts in its
account's month of `queued_at`. They are saved as version 3. The counts are never part of
undo.
