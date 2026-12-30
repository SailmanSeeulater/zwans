# In the terminal

The commands, the chat, and the ways to steer a task.

**On this page:** [Full screen](#full-screen) · [Commands](#commands) · [JSON output](#json-output) · [The chat](#the-chat) · [Goals](#goals) · [Plan mode](#plan-mode) · [Side questions](#side-questions) · [Questions for you](#questions-for-you) · [To-do list](#to-do-list) · [What to do next](#what-to-do-next)

## Full screen

```bash
zwans tui            # the whole terminal, with the same sessions, commands and approvals
zwans tui --demo     # watch it fix a bug: scripted, so no key and no cost
```

![The full-screen interface asking before it changes a file](screenshots/tui.png)

Put `interface = "full"` in the [config](setup.md) to have plain `zwans` open it. Where
there's no terminal to draw on, you get the chat below instead.

Every tool call is one line that opens: Tab goes into the conversation, ↑ and ↓ move, Space
opens or closes, `c` copies, and Esc goes back to your message. Clicking works too.

| Key | |
|---|---|
| Ctrl+K | Everything it can do: model, mode, theme, sessions, open every detail |
| `?` | All the keys, when your message is empty |
| Ctrl+S, Ctrl+F, Ctrl+B | Sessions, find, and the side pane with changed files, to-dos and context |
| → | Take the next step it suggests, in grey on the empty line |
| `y` `a` `n` | Answer a question: once, always, no |
| Ctrl+C | Stop the turn, or clear the message; twice quits |

What you send while a turn runs is read at its next step. Keys answer a question only once
it's been on the screen for half a second with nothing typed; with a message begun, Tab turns
to the question first. The themes are the web UI's, and Zwans remembers yours; until you pick
one it matches the terminal, light or dark. With `NO_COLOR` set there are none. To select text
with the mouse, hold Shift (Option in iTerm2), or give the mouse back to the terminal from
Ctrl+K.

## Commands

```bash
zwans                                        # chat in the current folder
zwans tui                                    # the same, full screen
zwans run "make the tests pass" -w path/to/project
zwans run "make the tests pass" --output json # one JSON object at the end, for scripts
zwans sessions                               # list saved sessions
zwans agents                                 # the agent types, for subagents and /agent
zwans --resume 20261008-1412                 # continue one (the start of its id is enough)
zwans --resume 20261008-1412 --rewind 3      # continue from the end of turn 3
zwans replay 20261008-1412                   # save it as an HTML page that plays it back
zwans session export 20261008-1412 > s.json  # the session as portable JSON
zwans session import s.json                  # a new session from such a file
zwans session fork 20261008-1412 --turn 3    # a new session from turn 3 of another
zwans pr follow                              # fix what CI and reviewers find on this branch's PR
zwans mcp                                    # check the MCP servers; zwans mcp login <name> signs in
zwans room "Monorepo or not?" -a ada=claude-haiku-5-5 -a bo=ollama/qwen3:8b  # agents talk
zwans race "fix the bug" -m claude-opus-5-6 -m claude-sonnet-5-6 --check "pytest -q"  # race
python examples/run_demo.py --scripted       # demo with a scripted model: free, offline
python examples/run_demo.py                  # the same demo with the real model
```

## JSON output

`zwans run --output json` writes one JSON object to standard output when the run ends.
`--output events` writes every event as a line of JSON while it runs, as in the saved
transcript, and the same object as its last line. Nothing else goes to standard output: what
Zwans would print goes to standard error.

```bash
zwans run "fix the failing test" --mode auto --output json | jq -r .text
```

| Field | What it holds |
|---|---|
| `status` | `done`, `refused`, `waiting`, `interrupted` or `failed` |
| `stop_reason`, `error` | Why the turn ended, as in the transcript, and what went wrong, or null |
| `text` | The model's last message |
| `files` | What the run changed: `path`, and `added`, `changed` or `deleted`. Null without checkpoints |
| `refused` | The calls that didn't run for want of permission: `tool`, `arguments`, `reason` |
| `waiting` | The call a [scheduled run](sessions.md#scheduled-runs) stopped at, or null |
| `cost_usd`, `session_cost_usd` | This run's cost, and the whole session's. Null for a model with no known price |
| `usage`, `seconds` | Model calls, tokens, and how long it took |
| `session`, `workspace`, `model` | `zwans --resume <session>` carries it on |
| `exit_code`, `version` | The exit code, and the version of this shape: 1 |

The object comes however the run ends: on an error, on Ctrl+C or SIGTERM, and when it couldn't
start, with `session` null. The exit code, the same without `--output`:

| Code | `status` | What happened |
|---|---|---|
| 0 | `done` | The turn ended normally, and no call was refused |
| 1 | `failed` | It stopped early: an error, the budget, the step limit |
| 2 | `failed` | It couldn't start |
| 3 | `waiting` | A scheduled run stopped for your approval |
| 4 | `refused` | The turn ended normally, but calls were refused for want of permission |
| 130 | `interrupted` | Ctrl+C |

`done` doesn't mean the task worked, so check the result itself. When you're there to answer,
calls you refuse yourself don't count: the code is 0.

Nobody is asked anything, even at a terminal, so a call that needs your approval is refused:
give the run the `--mode` or the rules it needs.

## The chat

Ctrl+C stops the running turn and keeps the conversation, including what the model had
written so far, marked as cut off. After each turn Zwans prints its cost, the context size,
and how much input came from the prompt cache.

A session is saved as soon as you send something, and one you close without sending anything
isn't kept; one you've undone or rewound to before its first turn is, with what it cost.
`zwans sessions` shows each one's turns, cost, folder and first message. A session keeps its
model, whether chosen with `--model` or `/model`, and its folder: `--resume` says so
when `-w` names another one, and works in the session's folder. A model Zwans doesn't know,
given with `--resume <id> --model <name>`, is kept only once it has answered, so a typo doesn't
stick to the session. A turn that fails before the model
answers, such as on an API error, is taken back, and in the chat your message goes back into
the input to send again; anything you typed ahead after it is dropped, so it isn't sent
without it. `--rewind` only drops turns from the conversation and leaves the files as they
are; `/rewind` and `/undo` in the chat take back the agent's changes to them too.

In a terminal, the model's answers are shown as markdown (headings, lists, tables, code), a
block at a time, and a status line under the output says what's running and for how long.
Each tool call gets one line, with its result under it: an Edit or Write shows its diff, a
command shows the last few lines of its output and its exit code, and a search or fetch
shows what it found. Piped to a file, the output is plain text.

In the chat, Enter sends and Esc then Enter (or Ctrl+J) starts a new line; pasted text keeps
its lines. Up and Down go through earlier messages, kept in `~/.zwans/history`. Ctrl+C clears
what you've typed, and Ctrl+D quits. A line under the prompt shows the model, the mode, the
context size and the session's cost so far, then key hints; in a narrow terminal the hints go
first, then the end of the status, so the line never wraps. What you type while a turn runs isn't shown; it
waits for the prompt, and each line of it is then sent as its own message, while a paste goes
as one. Ctrl+C drops it along with the turn. A question to approve a tool call drops what
was typed before it, as it may have been meant as the answer: only what you type after the
question answers it, and the earlier text isn't sent to the model afterwards either. Resuming
a session in the chat shows its last three turns again.

Write `@path` to send a file's text along with the message, or a folder's listing, so the
model doesn't spend a step reading it; Tab completes the path. Files over 100,000 characters
are left for the model to read in parts.

`@path` to a PNG, JPEG, GIF or WebP image sends the image itself, so you can ask about a
screenshot or a design. The model can look at images too: its Read tool shows it an image
file instead of refusing it. Images can be up to 3.75 MB, and each costs about 1,600 tokens.

`@path` to a file that isn't text, such as a PDF, a spreadsheet or a video, names it in the
message with the tool that opens it (Read, Data, Video, Archive). A file outside the
workspace can be sent by its full path, `@/Users/me/Downloads/report.pdf` or
`@~/Desktop/data.csv` (dragging a file onto the terminal types its path, with `\ ` before
spaces, which works too): it's copied into `.zwans/attachments/` and sent as the web UI
sends an [attached file](web-ui.md). In a chat, which has no tools, only text, images and PDFs
can be sent.

| Command | Does |
|---|---|
| `/help` | Lists the commands |
| `/clear` | Starts a new session in the same workspace, after saying what the old one cost |
| `/undo [all]` | Undoes the last turn: takes back the agent's changes to the files and drops it from the conversation. Stops if you've changed those files since, unless you add `all` (see [Undo and redo](sessions.md#undo-and-redo)) |
| `/redo` | Brings back what the last `/undo` or `/rewind` took: the files and the turns (see [Undo and redo](sessions.md#undo-and-redo)) |
| `/rewind [turn] [all]` | Lists the turns and the files the agent changed in each, or goes back to before one, as `/undo` does |
| `/fork [turn] [--keep-files]` | Starts a new session from this one, with the conversation up to a turn (the last by default), and switches to it (see [Forks](sessions.md#forks)) |
| `/study <topic>` | Has the model learn a topic from the web and GitHub before working on it |
| `/compact` | Summarizes the older messages now, to free up context |
| `/btw <question>` | Asks a side question: answered from the conversation so far, and not added to it (see [Side questions](#side-questions)) |
| `/model [name]` | Lists the models Zwans knows, or switches to one for the rest of the session (Tab completes the name; for any other model, use `zwans --resume <id> --model <name>`, or `zwans --model <name>` for a new session) |
| `/cost` | What the session has cost, and how full its context is |
| `/budget [dollars]` | Shows the session's spending cap, or sets one (`/budget 2`, `/budget off`); turns stop before the first model call after it's spent, or that has [no known price](models.md#budgets-and-prices) |
| `/loop [rounds] [fresh] until <check> [task]` | Keeps working until a check passes: Zwans runs the check (say `pytest -q`) after each turn and sends the model what fails, for at most 5 turns unless `rounds` says otherwise. Quote a check with spaces when a task follows: `/loop 8 until "npm test" fix the dates`. With `fresh`, each round starts with a clean conversation (see below the table) |
| `/goal [objective \| pause \| resume \| clear \| rounds <n>]` | Sets the session a goal and keeps working on it, round after round, until the model marks it complete or blocked (see [Goals](#goals)); alone, shows the goal |
| `/plan [task \| off]` | Plan mode: the model looks and replies with a plan, and nothing changes until `/go` (see [Plan mode](#plan-mode)). With a task, sends it; `/plan off` leaves without carrying the plan out |
| `/go` | Approves the plan: plan mode goes off and the model carries it out |
| `/<name> [arguments]` | Runs a command of your own, from `.zwans/commands/<name>.md` or `~/.zwans/commands/<name>.md` (see [Your own commands](extending.md#your-own-commands)), or a skill, such as `/debug <task>` |
| `/resume [n]` | Lists recent sessions in this workspace, or switches to one |
| `/exit` | Quits |

`/loop fresh` (`/loop 10 fresh until pytest -q`) runs each round as a new agent with an empty
conversation, as DeepSeek Harness's "Ralph" loop does. It gets the task, the check's failing
output, which round it is, and the previous round's report (its start and end, about 4,000
characters), and must end with a report for the next round; the workspace's files are its
memory. It runs on the session's model, tools, permissions and hooks. The session's own
conversation keeps only a short record of each round and its report, so you can carry on
talking afterwards, and each round is a turn: `/undo` takes back one round at a time. Prefer
it for long tasks whose context would otherwise fill up and compact again and again (see
[findings](findings.md), "2. Compaction"). The cost is that each round re-reads the files
it needs, which a plain `/loop`'s conversation would still hold.

Everything is kept in `~/.zwans/`: sessions in `sessions.db`, an event log per session in
`transcripts/`, and the full text of tool output too long for the conversation in
`tool-output/`, where the model can `Read` and `Grep` it. A command's output over 2 MB is
already cut in the middle as it runs, and the model is told so.

`Grep` and `Glob` skip what `.gitignore` leaves out, and also `node_modules`, `.venv` and
the other folders checkpoints leave out, unless the path searched is inside one of them or
the glob names one.

## Goals

`/loop until <check>` is for a task whose end is a command that passes. Many tasks have no
such command: "migrate the settings page to the new form library" is done when the agent,
having looked, says it is. For those, `/goal <objective>` sets the session a goal and starts
on it at once. Each round is an ordinary turn. After the first, which sends the objective,
Zwans sends a short reminder that the goal isn't marked complete yet, until the model calls
its `Goal` tool with `complete` (and a line on what was done) or `blocked` (and what it
needs from you), or 10 rounds have run (`/goal rounds <n>` sets 1 to 50), or a turn stops
early: interrupted, out of budget or on an error. So: a check command to pass, `/loop
until`; no such command, `/goal`.

- `/goal` alone shows the goal, its state and the rounds it has had.
- `/goal pause`, `/goal resume` and `/goal clear` do what they say. When the rounds run out
  the goal stays active, and `/goal resume` gives it as many again. A new goal replaces a
  complete or blocked one; an active or paused one has to be cleared first.
- These are commands only as exactly those words: `/goal clear out the old fixtures` sets
  that as the goal.
- Only you set, resume or change a goal; the model can only mark the active one complete
  or blocked, and subagents don't get the tool. `blocked` is refused in the goal's first
  round, so the model tries another approach before giving up.
- While a goal is active, each message carries a note with the objective, including what
  you type between runs, which stays a single turn: a `Goal` call in it still counts. As
  with plan mode the note goes with the message, not into the system prompt, and you don't
  see it in the conversation.
- The goal is saved with the session. Resumed, forked, undone or imported, an active goal
  comes back paused, so nothing starts working on its own; `/goal resume` carries on.
  Exports carry it.

The terminal chat prints each change on a dim `[goal: ...]` line. In the web UI, a bar above
the message box shows the goal, its state and its rounds, with Pause, Resume and Clear, and
`/goal` works from the message box as in the terminal. Goals need someone there to set them:
`zwans run` without a terminal and evals don't offer the `Goal` tool.

## Plan mode

For a task you'd rather see thought through before anything changes, `/plan <task>` asks
for a plan first. The model reads what it needs and replies with what it found, the steps
with the files each one changes, how it will check the work, and anything it needs you to
decide. While plan mode is on, calls are judged as in `read-only` mode whatever `--mode`
says, and your allow rules (and "always" answers) don't widen that, so nothing is edited,
run or fetched; a refused call tells the model it's in plan mode. Reply to change the plan,
then `/go` to carry it out: plan mode goes off, the permissions are what they were, and the
model is told the plan was approved. `/plan off` leaves without it.

In the web UI, the checklist button beside the message box turns plan mode on and off, the
header says Plan while it's on, and a bar above the message box has **Carry out the plan**
once there is one. The note asking for a plan goes with each message rather than into the
system prompt, which stays the same so earlier turns stay cached; you don't see it in the
conversation.

## Side questions

`/btw why did you pick that file?` asks the model something about the work without making
it part of the work. The question goes with the whole conversation so far, so the answer
knows what has been read and done; neither the question nor the answer is added to the
conversation, so the next turn carries on as if you hadn't asked, and nothing is spent
re-reading it later. The model gets no tools for it: it answers from what's already there,
and a reply that tries to call one is reported as no answer.

- **In the web UI and the desktop app** it can be asked while a turn is running, which is
  neither stopped nor told. The answer appears above the message box as it's written; Esc or
  the cross puts it away, which also stops an answer still being written. It isn't saved:
  reload the page and it's gone.
- **In the terminal chat** it's asked between turns, since nothing is read from the keyboard
  while a turn runs, and the answer prints dimmed.

It is a model call like any other, so it counts towards what the session cost and towards
`/budget`, and a spent budget refuses it. The request starts with the same system prompt,
tools and messages as the turn's own, so with a provider that caches prompts nearly all of it
is read from the cache. A local server that runs one request at a time (Ollama's default for
a large model) answers a question asked mid-turn once the step it's on has finished.

## Questions for you

`AskUser` lets the model put a question to you, with up to four answers to choose from,
and carry on with the answer. The web UI shows it above the message box with a button per
answer, and what you type instead is the answer too; the terminal chat asks on a line of
its own. It is offered only where someone can answer: not in `zwans run` without a
terminal, and not in evals. `zwans attach` shows the question as a tool call but can't
answer it yet.

## To-do list

For a task with several steps, the model keeps a checklist with the `TodoWrite` tool and
updates it as it goes. The terminal prints it each time it changes; the web UI pins it above
the message box while the turn runs. Set `todos = false` to turn it off.

## What to do next

When a turn ends, Zwans suggests what to send next, from what happened in it: files changed
and nothing checked them, so "Run the tests"; the tests failed, so "Fix the failing tests";
they passed, so "Commit this"; the reply ended by offering to do something, so "Yes, go
ahead"; the reply was cut off, so "Keep going". They cost nothing, as no model is asked, and
a turn that only answered a question suggests nothing. The web UI shows them as buttons
above the message box, which send them with a click. The terminal prints them after the
turn and shows the first in grey on the empty input line: Right arrow fills it in, and typing
the start of another fills in that one. Set `suggestions = false` to turn them off.
