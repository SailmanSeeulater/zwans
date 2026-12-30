# Several agents

Subagents, agent types, rooms and races.

**On this page:** [Subagents](#subagents) · [Rooms](#rooms) · [Races](#races)

## Subagents

The `Task` tool hands a piece of work to a subagent: the same loop with a fresh
conversation, a subset of the tools if the model names one, and at most
`subagent_max_steps` model calls. Only its final report comes back, so a search through
many files costs the main conversation one result. Several `Task` calls in one response run
at the same time. A subagent's calls go through the same policy and hooks (other than stop
hooks), and show in the terminal as indented lines. Set `subagents = false` to turn it off.

Subagents run on the session's model unless `subagent_model` names another. Most of what
they do is searching and reading, which a cheaper model does nearly as well, so an Opus
session can hand its legwork to Haiku at a fortieth of the price per token:

```toml
model = "claude-opus-5-6"
subagent_model = "claude-haiku-5-5"   # or a local one: "ollama/qwen3-coder:30b"
```

`/model` changes the session's model only; subagents stay on theirs. Their cost counts at
their own model's prices.

### Agent types

An agent type is a subagent defined once: its instructions, the model it runs on, the tools
it may use and how many steps it gets. The model sees each type's name and description in
the `Task` tool and starts one by name, so the same cheap, read-only reviewer runs each time
it's asked for, rather than whatever brief the model thought to write that day. Three come
with Zwans:

- `explore` searches the codebase and reports where things are and how they work. It may
  only read: `Read`, `Glob`, `Grep`, `Outline`, `References` and `History`.
- `reviewer` reviews a change for bugs and reports each as `path:line` with the case that
  fails, checking each before it reports it. It reads, looks at the session's changes and
  runs the tests, and edits nothing.
- `coder` implements a precise brief and checks it with the tests, in its own copy of the
  workspace (see "Isolated subagents" below), so several can write code at once.

Add your own as a Markdown file in a project's `.zwans/agents/` or in `~/.zwans/agents/`:

```markdown
---
name: security
description: Checks a change for injection, secrets in code and unsafe file access. Use before a change that handles user input is done.
model: claude-haiku-5-5
tools: Read, Glob, Grep, References
max_steps: 20
---
You review code for security problems. For each one, give path:line, what an attacker
would send, and what they would get. Report only what you can show in the code.
```

Only `description` is needed. The name is the file's unless `name` gives another. Without
`model` (or with `inherit`) it runs on `subagent_model`, or the session's model; without
`tools` it gets all the session's, except `Task`; without `max_steps`, `subagent_max_steps`.
`isolation: copy` (or `worktree`, as Claude Code writes it) runs it in a copy of the workspace.
`permissions: read-only` (or `ask`) makes the policy stricter for it; no agent file makes it
looser. A tool the file names that the session doesn't have is left out. The rest of the file is
its instructions, given to it on top of the session's prompt. A project's type replaces
the user's of the same name, and the user's replaces one that comes with Zwans.

Claude Code's subagents, in `.claude/agents/`, work as they are: `model: haiku`, `sonnet`
and `opus` stand for the latest of each. `zwans agents` lists the types a project has, with
each one's model, tools and file. Set `builtin_agents = false` to leave out the three that
come with Zwans.

To have the model split up a task, say how in the prompt:

```bash
zwans run --mode read-only "Audit src/zwans/tools: start one reviewer agent per file, in parallel, then check what they report and list the real bugs."
```

### Working as an agent

An agent type can also be the session's own agent, as OpenCode's primary agents are:
`/agent reviewer` in the chat, `--agent reviewer` on the command line, or `/agent reviewer`
in the web UI's message box. `/agent` alone lists the types there are, and `/agent off` goes
back to none. While one is on:

- its instructions go with each message you send, so the conversation works as that agent.
  They travel in your message, like plan mode's note, rather than in the system prompt, so
  the earlier turns stay cached, and you don't see them in the conversation;
- a call to a tool its `tools` don't list is refused, and the model is told why. The tools
  stay offered, which keeps the cache too;
- its `model`, if it names one, is the session's model until you switch it off;
- `permissions: read-only` (or `ask`) makes the policy stricter while it's on, for the
  subagents it starts too. An agent never
  makes the policy looser, so a project's agent file can't let anything run that your policy
  wouldn't; `permissions: auto` does nothing under an `ask` policy.

Two lines in an agent file's header say where it can be used: `mode: primary` keeps it out
of the Task tool, and `mode: subagent` keeps it out of `/agent` (as `coder` is, since it
works in a copy of the workspace). Left out, it can be either. A docs writer that may only
read code and write Markdown, on a cheaper model, looks like this:

```markdown
---
description: Writes and updates the docs to match the code.
mode: primary
model: claude-sonnet-5-6
tools: Read, Glob, Grep, Outline, Write, Edit
---
You keep README.md and docs/ in step with the code. Read the code before you describe it,
and never change a source file.
```

The session's header in the web UI shows the agent's name. Which agent is on isn't saved
with the session, so a resumed session starts without one.

### Isolated subagents

Subagents started in one response run at the same time, and normally in the same folder, so
two that edit the same file can undo each other's work. An isolated subagent works in a copy
of the workspace instead, and when it finishes, what it changed is applied to the real
workspace, one subagent at a time. Changes to different parts of a file are merged, as git
merges them. Where two subagents changed the same lines, the file is left with conflict
markers (`<<<<<<< ours` for what the workspace had, `>>>>>>> theirs` for this subagent's),
the report says so, and the main model resolves them. A subagent is isolated when its agent
type says `isolation: copy`, as `coder` does, or when the model passes `isolated: true`.

The copy is made the way checkpoints are, in a git repository of Zwans's own under
`~/.zwans/isolated/`, so the folder doesn't need to be a git repository and the project's
branches, index and history are never touched. It holds your uncommitted changes and the
main model's edits so far. Files `.gitignore` leaves out aren't copied; `node_modules`,
`.venv` and `venv` are linked into the copy instead, so its tests can run, and what a
subagent changes in them isn't brought back. The subagent can't reach the real workspace:
its tools, commands and permission checks all work in the copy. A subagent that stops before
finishing, or whose changes can't be applied (it changed a file that has since been
deleted, say), leaves its copy in place and its report says where. Undoing the turn with
`/rewind` undoes the applied changes too.

This lets an expensive model plan and review while cheaper ones write the code:

```toml
model = "claude-opus-5-6"
subagent_model = "ollama/qwen3-coder:30b"   # what coder runs on, unless its file names a model
```

```bash
zwans run --mode auto "Add CSV export to the report command. Plan it, give each part to a coder agent with an exact brief, then have the reviewer check the result and fix what's wrong."
```

Isolation needs commands to run on this machine: the `local` or `seatbelt` executor. With
`docker` or `jail`, which see only the workspace folder, an isolated subagent is refused
with a message saying so.

## Rooms

A room is a conversation between several agents, each on a model of its own, about a topic
you give it. Agents speak one at a time: the next is whoever the last line mentions as
`@Name`, or else whoever has waited longest. Each agent sees the conversation from its own
side, with its own lines as its turns and everyone else's tagged `[Name]: ...`, so Claude,
OpenAI-compatible servers and local models can share a room.

```bash
zwans room "Should a three-person startup use a monorepo?" \
  -a ada=claude-haiku-5-5 -a bo=claude-sonnet-5-6 -a cy=ollama/qwen2.5 \
  --persona bo="a skeptical staff engineer" --turns 6 --budget 0.25
zwans room --list                              # saved rooms
zwans room --resume 20261121-1852              # carry on with one
```

After each run of turns you can say something (mention `@Name` to choose who answers),
press Enter for another run, or type `/quit`. Ctrl+C stops the agent that's speaking, and
what it had said is kept, marked as cut off. `--budget` stops the room before a turn once it
has spent that much in all. Rooms have no tools, so agents only talk (and search the web,
where their provider offers it). Each room is saved in `~/.zwans/rooms/` after every line.
In the web UI, Rooms in the sidebar sets one up, with a model menu for each agent.

## Races

A race gives one task to two models at once, each in its own copy of the folder, so you can
watch them side by side and keep the better result. The copies live in `~/.zwans/races/`,
made with the project's files and git history; dependency folders such as `node_modules`
and `.venv` are linked rather than copied. Your folder isn't touched until you keep one
side: Keep this result copies the files that model changed (and deletes the ones it deleted)
into it.

Races are in the web UI: Races in the sidebar takes the task, the folder, a model for each
side and a budget. The budget is shared, so with $5 both sides stop before their next model
call once they've spent $5 between them (or before the first, if a side's model has
[no known price](models.md#budgets-and-prices)); each side's own `budget` from the config still
applies too. The race page shows each side's conversation live, a bar of what each has spent,
and answers each side's permission questions in place. A race costs what the two sessions
cost: there's no extra model call for running one. The shared cap is held by the running
server, so after `zwans serve` restarts, only each side's own `budget` applies.

A side can also be an agent type (see [Working as an agent](#working-as-an-agent)), so a
race compares two agents as well as two models: pick one next to each side's model, or
leave it at No agent. Each side then works as that agent, as `--agent` would make it: its
instructions, its tools, its permissions and, when its file names one, its model. Racing
your own agent file against no agent, on the same model, shows what the file itself
changes. Only types that can be the session's agent are offered (`mode: subagent` ones,
such as the built-in `coder`, can't).

A check judges both sides the same way. Give a command, such as `pytest -q`, and it runs in
each side's copy once that side's turn ends, with the same executor (a Docker side's check
runs in its container). Exit code 0 passes; the lane shows passed or failed, with the end of
the output on hover. Check again runs it in both copies after you've given a side more turns.

`zwans race` runs one from the terminal:

```bash
zwans race "Make the failing test pass" --agent careful --agent off --check "pytest -q" --mode auto --budget 2
zwans race "Fix the bug" -m claude-opus-5-6 -m claude-sonnet-5-6
```

`--model` and `--agent` each go once for both sides or twice for one each; `--agent off`
leaves a side without one. Both sides run at once, each call printed on a line marked A or
B, and the end shows how each turn ended, its turns, cost, files changed and what the check
said. The exit code is 0 when a side passed the check (or, with no check, both finished). A
terminal race can't ask anything, so permission questions are refused: use `--mode auto` to
let edits and local commands run. The race is saved like the web UI's, so Races lists it and
Keep this result works there.
