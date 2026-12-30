# Sessions

Undoing, forking, sharing and shipping a session, and running one on a schedule.

**On this page:** [Checkpoints](#checkpoints) · [Undo and redo](#undo-and-redo) · [Forks](#forks) · [Exporting and importing sessions](#exporting-and-importing-sessions) · [Replays](#replays) · [Long sessions](#long-sessions) · [Notes between sessions](#notes-between-sessions) · [Shipping a session's work](#shipping-a-sessions-work) · [Following a pull request](#following-a-pull-request) · [Scheduled runs](#scheduled-runs) · [Background commands](#background-commands)

## Checkpoints

As each turn starts and ends, Zwans snapshots the workspace into a git repository of its own
in `~/.zwans/checkpoints/`, so `/undo` and `/rewind` can put the files back. It never touches
the project's `.git`, and it works in folders that aren't git repositories. After an undo,
the prompt of the undone turn is back in the input line, to edit and send again.

The two snapshots also tell your changes from the agent's: what changes during a turn is the
agent's, and what changes between turns is yours. That goes by time, not by who typed, so a
file you save while a turn runs counts as the agent's, and what a command left running writes
after its turn counts as yours. Turns from before Zwans noted their ends, or that were killed,
count up to the next turn's start.

A snapshot holds what git would, so files the project's `.gitignore` leaves out, and folders
like `node_modules`, aren't brought back. Nor is anything a command did outside the
workspace, such as installing a package. If snapshotting takes over a minute, or fails (as
when the workspace is moved or deleted mid-session), checkpoints turn off for the session and
Zwans says why. Set `checkpoints = false` to turn them off yourself.

## Undo and redo

`/undo` takes back the last turn, and `/rewind <turn>` that turn and every later one. Only the
agent's changes go: files that only you changed stay as they are. If you've changed a file
since the agent did, undoing it would take your changes too, so nothing is undone and Zwans
names the file. `/undo all`, or `/rewind <turn> all`, takes those as well.

`/undo` and `/rewind` keep what they take back: a snapshot of the files as they were, and
the dropped turns with their events. `/redo` brings back the latest one's: the files it put
back return to how they were, and its turns come back at the end of the conversation. Several
undos are redone one at a time, newest first. Sending a new turn forgets them, as in an
editor, since what it builds on isn't what the undone turns built on.

A redo leaves alone files you changed since the undo, unless they're among the files it would
bring back: then it stops, names them, and changes nothing, so it never overwrites your work.
Put them back as they were, or keep going without the redo. The redone turns' model calls
were paid for once, and the usage page counts them once.

In the web UI, an undone turn leaves a *Redo* bar above the message box until the next turn,
and `/undo` and `/redo` work there too. Redo needs checkpoints, as undo does.

## Forks

`/fork [turn]` starts a new session from this one, with the conversation up to the end of
that turn (the last, by default), and switches to it; the old one stays as it was, and
`/resume` goes back. Its title says where it came from: "Fork of Fix the login bug at turn 3".
It works in the same folder and starts with the original's checkpoints, so its turns can be
undone too. A fork costs nothing until it's used, and its copied turns aren't counted again
on the usage page.

Forking at an earlier turn also puts the workspace's files back as they were after that turn,
since the fork's conversation ends there. What the later turns changed is kept as an undo in
the fork, so `/redo` there brings it back. The original session's later changes are then gone
from the folder until that redo, so `--keep-files` forks only the conversation and leaves the
files as they are. In the web UI, each finished turn has a fork button next to copy and retry,
and the header's fork button forks at the last turn; `/fork 3 --keep-files` works there too.
From the command line, `zwans session fork <id> --turn 3 [--keep-files]` makes the fork
without opening it.

## Exporting and importing sessions

`zwans session export <id> > session.json` writes a session as portable JSON: its messages,
its events, and what it is (title, model, folder, system prompt), with a format name and
version. Keys and tokens that look like secrets are masked, as in a [replay](#replays), and
thinking blocks are left out. What it cost isn't included. `-o file` writes to a file.

`zwans session import session.json` makes a new session from such a file, in the folder it
worked in when that's on this machine, or in `--workspace <folder>`; the system prompt's
folder is changed to match. An exported chat becomes a new chat. An import checks the whole
file before saving anything: one that isn't an export, one from a newer Zwans (a higher format
version), or a part that doesn't validate is refused, saying which. Its checkpoints don't
travel, so the imported turns can't be undone, and its calls aren't counted on this machine's
usage page.

In the web UI, each session's ⋯ menu in the sidebar has *Export*, and *Import a session* under
the list takes a file; when its folder isn't here, it asks for one.

## Replays

`zwans replay <id>` writes a session as one HTML file, `zwans-replay-<id>.html` (or where
`-o` says), and the Share button in a session's header in the web UI saves the same file.
It plays the session back in any browser with nothing else needed, so you can send it to
anyone: prompts, replies as they streamed, tool calls with their output and diffs,
approvals, steering and `/loop` checks, timed as they happened. Waits longer than a few
seconds are shortened, so a slow command or time spent reading doesn't stall the replay.
There's play and pause, a track to scrub with a mark at each turn, 1× to 8× speed, and
`#t=30` at the end of the file's address starts it 30 seconds in. Space plays and pauses,
and ← and → skip 5 seconds.

Before anything goes in, it's scrubbed: provider keys, GitHub, Slack, AWS and Google keys,
bearer tokens, private keys, and `NAME=value` where the name says key, token, secret or
password are masked, and your home folder shows as `~`. Thinking isn't included. Masking
goes by what secrets usually look like, so read the replay before you share it if the session
handled anything sensitive.

## Long sessions

When the conversation passes `compact_at` tokens, Zwans has the model write handoff notes
for the older part and keeps the latest `keep_messages` messages word for word. Set
`compact_at` well above what one task needs at once: below that, Zwans compacts again and
again, and the agent re-reads what was summarized (see [docs/findings.md](findings.md)).
`compact_model` names a cheaper model to write the notes (`claude-sonnet-5-6`, say); the
session's model still decides when it's time, from its own context window. If a request
still turns out too long for the model (one huge tool result, or a local server whose window
is smaller than its `context_window` says), Zwans compacts right away and sends it again,
once per turn, instead of ending the turn with the provider's error.

## Notes between sessions

`Memory` keeps short notes about a project: how its tests are run, what a folder is for.
They go into the system prompt of every later session in the same folder. Each note is a
fact, not a list of steps, and is kept with its evidence (what showed it true: a command and
its output, a file and line, your words) and the day it was last seen to hold:

```
- Run the tests with `make check`, not pytest. [shown by: make check: 41 passed; checked 2026-11-22]
```

A later session weighs a note by what backs it, checks one before relying on it, and removes
it when what it sees says otherwise, rather than following a stale instruction. `confirm`
records fresh evidence for a note seen to hold again. Notes kept before evidence existed
load as they were, marked "no evidence kept". The notes are in
`~/.zwans/memory/`, one file per workspace, not in the project. Writing one is judged like
changing a file: it asks in `ask` mode, and after untrusted content has been read it
follows the rule for writes, so a web page can't leave instructions for the next session.

## Shipping a session's work

In the web UI, the Changes tab beside a session has a Ship button: it commits the files the
agent changed on a branch, pushes the branch, and opens a pull request, in one go. The
branch name, commit title and description start from the session (its title, its last
reply and the files it changed, made without a model call, so it costs nothing) and you
edit them before pressing the button.

You choose the files. The ones only the agent changed are ticked. Files with your changes too
are listed apart and left out until you tick them, since a file is committed whole; that
includes changes you hadn't committed when the session began. Files only you changed are
listed last. If a ticked file changes after you open the box, nothing is committed and Zwans
names it, so what goes in is what was there when you looked.

Working on the repository's main branch, it makes a new branch (`zwans/<title>`); on
another branch, it commits there. Pushing needs a remote called `origin`, and the pull
request needs it on GitHub with GitHub's `gh` command installed and signed in (`gh auth
login`). Each step reports what it did, so a refused push leaves the commit in place and
says why. Git and gh run in the project's folder with your own setup, so commit signing,
hooks and credentials work as they do in your terminal, but for Zwans's own API keys, which
they don't see.

## Following a pull request

Once the pull request is open, Zwans can stay with it: when CI fails it fixes the cause, and
when someone who can write to the repository asks for a change, it makes it. Press **Follow
it** after shipping, or run it in the branch's folder:

```bash
zwans pr follow                     # the current branch's pull request
zwans pr follow 12 --rounds 3 --budget 1 --every 120 --check "make test"
```

**Starting it is your consent to commit and push fixes to that branch.** It never merges,
approves, closes, replies, resolves threads or force-pushes, and the permission mode and
rules still decide what the model may do. It works in the session that shipped the pull
request when there is one.

It looks at GitHub through `gh` every minute, less often while nothing changes, and looking
costs nothing. Everything that's wrong once CI has finished goes in one round: a turn with
the failing jobs' log lines and the comments, then your project's tests (or `--check`), then
a commit of the files the round changed. By default it stops after 5 rounds or $2.

It ends when the pull request is green with nothing left to answer, merged or closed. It also
stops, and says why, when:

- a failure is still there after two tries, or a round changes nothing
- the tests here keep failing, so nothing is pushed
- someone else's push can't be brought in by fast-forward, or the branch was rewritten
- the fix is in a file that also has your uncommitted changes
- the fix changes `.github/`, or adds what looks like a key: look at those yourself

A check that fails the same way on the base branch is left alone and named at the end.
Comments from bots and people without write access are only listed for you. Logs and comments
are quoted to the model as untrusted content, which tightens the rules for the session as a
web page would. Comments made before your last commit count as answered, except open threads
on the diff.

At the end you get a summary with a suggested reply to each comment. When a call needs your
OK and nobody is there, the command exits with code 3 and keeps its place: run it again to
answer. While a round runs, leave the folder alone: whatever changes in it then counts as
the round's work.

## Scheduled runs

`zwans schedule` has Zwans do a task on a cron schedule, with nobody watching:

```bash
zwans schedule add "0 9 * * 1-5" "Run the tests and tell me what broke" -w ~/code/app -n tests
zwans schedule add "30 7 * * *" "Summarize today's news about AI chips" --model ollama/qwen3:8b
zwans schedule list                 # when each runs next, and its last log
zwans schedule run tests            # once now, exactly as it runs on schedule
zwans schedule answer tests         # allow or refuse what a run stopped to ask you
zwans schedule remove tests
```

Each run is `zwans run` on the task, in its folder, saved as a session (`zwans --resume`
picks it up), with its output in `~/.zwans/schedule-logs/<name>/` and a desktop notification
when it ends. On macOS the first schedule installs a launchd agent that checks once a minute
(`~/Library/LaunchAgents/dev.zwans.schedules.plist`), and removing the last one takes it out
again. On Linux, `add` prints the crontab line to add; Zwans doesn't edit your crontab.

When a run comes to something that needs your approval, it saves its place, stops, and sends
a notification. Answer whenever you like: `zwans schedule answer tests` shows what it wants
to do, with the diff, and the run goes on in the background from there. Opening the session
works too, with `zwans --resume` or in the web UI, where the sidebar marks it.

- Nothing runs while it waits, not even the schedule's next runs, and you're reminded once a
  day at most. The wait has no time limit and survives a restart.
- You approve the change you were shown. If the file has changed since, so that the edit
  would now do something else, it asks again.
- Only one answer counts, wherever it comes from. If you send the session a message instead,
  the call isn't run.
- A subagent's call can't wait, so it's refused, and the run goes on without it.
- `zwans schedule add ... --refuse` refuses such calls instead of waiting.

Nobody is watching, so a scheduled run is held in:

- The mode is `ask` unless `--mode` says otherwise, so it reads, searches and runs what your
  rules allow, and asks before it changes anything else. `--mode auto` lets it edit files and
  run local commands in its folder unattended; network commands still ask. `--mode read-only`
  only reads.
- Each run has a `--budget`, $1 unless you say otherwise. It's checked before each model call,
  so a run can go over by one call. A model whose price Zwans doesn't know can't be scheduled
  until the config [gives its price](models.md#budgets-and-prices).
- With `--refuse`, a run that finished with calls refused says so, and exits with code 4.
- A run doesn't start while the same schedule's last run is still going, and a laptop that
  slept through several runs does one when it wakes.
- It runs from `~/.zwans`, not the project, and the background job is given only `PATH` and
  where Zwans's home and config are: never a key. Keys come from `~/.zwans/.env`, so put
  them there for scheduled runs that use a paid model.

## Background commands

For a command that keeps running, such as a dev server or a watcher, the model sets
`run_in_background` on `Bash`. It gets a job id (`bg1`, ...) back at once, reads what the job
has printed since it last looked with `BashOutput` (which can wait for it to finish), and
stops it with `KillBash`. Jobs run through the same executor and policy as other commands,
and keep the last megabyte of their output. A job is stopped with everything it started,
including what's still running after its shell has exited (`server & echo started`), by
`KillBash` or when the session closes: on Ctrl+D, `exit`, the end of `zwans run`, SIGTERM,
or the terminal closing (SIGHUP; Zwans then exits with 128 plus the signal's number). A
command run without `run_in_background` has whatever it left running stopped when it exits.

The model doesn't need to poll `BashOutput` to learn that a job ended: Zwans tells it, in a
note marked as coming from Zwans rather than the user, with the job's command, its exit code,
and the output it hasn't read (only the end, when that's over about 2,000 characters; the
rest stays for `BashOutput`). A job that ends during a turn is told about after the next tool
results, or, when the model was about to finish, in a message that gives it one more step.
One that ends between turns is told about with the next prompt. In the web UI, it starts a
turn by itself instead, at most three in a row before someone sends a message, and never past
the budget; `background_wake = false` turns that off. Each job is told about once: a
`BashOutput` that saw it finish, or `KillBash`, counts, and a job whose shell exited but left
something running (`server & echo started`) hasn't finished yet. Whoever started a job hears
about it: a subagent isn't told about the session's jobs, and a job a subagent left running
becomes the session's once that subagent is done.
