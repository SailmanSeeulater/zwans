# OpenCode and Zwans

This compares Zwans with [OpenCode](https://opencode.ai) (github.com/anomalyco/opencode, formerly
sst/opencode), the most popular open-source coding agent, as of 29 November 2026. It covers
what OpenCode is, how each of its features stacks up against Zwans, what this branch added
because of it, and what was left out and why.

## Two OpenCodes

There are two lines, and most write-ups mix them up.

- **OpenCode 2** shipped in mid-October 2026 (v2.4.3 on 29 November). opencode.ai/docs now
  covers only V2. It runs one background service per user, and the terminal UI, a minimal
  `opencode mini`, an Electron desktop app, a web UI and iOS and Android apps all connect to
  it. It brought a new plugin API, a new server API (`/api/...`, 195 OpenAPI operations) and
  new SDKs, and moved terminal settings into one `~/.config/opencode/cli.json`.
- **OpenCode 1** (v1.19.6, still maintained, docs at opencode.ai/v1/docs) started a terminal
  UI with an HTTP server inside it on a random port. That server had no authentication before
  1.0.216 (CVE-2026-22812, CVSS 8.8: any web page could run shell commands).

V2 **dropped language servers**: it reads the `lsp` setting and ignores it, and tells users to
run linters and type checkers instead. Share links, `doom_loop` and the GitHub Action appear
only in the V1 docs. Where the two differ, this document says which it means.

Both are MIT-licensed TypeScript, with about 230,000 stars. The terminal UI is built on
OpenTUI, a Zig renderer with SolidJS bindings.

## What OpenCode does

**Models.** The provider and model catalog comes from models.dev, an open catalog the OpenCode
team keeps. `/connect` or `opencode auth login` adds a provider, and V2 keeps several accounts
per provider. Models are written `provider/model#variant`, where a variant carries reasoning
effort and sampling settings. V2 finds Ollama, LM Studio and vLLM running locally. A cheap
model writes titles (`small_model` in V1, `agents.title.model` in V2). Anthropic has blocked
Claude Pro and Max sign-in in third-party tools since January 2026, so Claude in OpenCode is
paid by API key.

**Agents.** Two primary agents, *build* (everything) and *plan* (no edits but plan files), and
two subagents, *general* and *explore* (read-only). Tab (Shift+Tab in V2) switches the
primary agent. An agent is a Markdown file in `.opencode/agents/` whose front matter sets
`description`, `mode` (`primary`, `subagent` or `all`), `model`, `permissions` and `steps`,
and whose body is the system prompt. The primary agent calls subagents with a `task` tool
(`subagent` in V2), and the user can write `@general ...`. In V2, subagents always run in the
background and report when done. Each subagent's conversation is a child session you can open.

**Permissions.** V2's are an ordered list of `{action, resource, effect}` rules where the last
match wins and anything unmatched asks. The defaults allow everything except reading `.env`
files; *plan* denies edits and *explore* denies everything but reading, searching, shell and
web. Leaving the project folder is allowed by default in V2 (V1 asked). "Always" saves a
project-wide pattern such as `git status *`. A shell parser splits compound commands, and
refuses what it can't parse when any shell rule denies. Administrators can set hard denies
through system config or MDM. V1 also had `doom_loop`, which asked when the same call was made
three times with the same input.

**Commands.** A Markdown file in `.opencode/commands/` is a slash command, with `$ARGUMENTS`
and `$1`... placeholders. `` !`cmd` `` puts a shell command's output in the text when the
command is used, outside the permission system. Front matter can switch the `agent`, pick a
`model`, or run the command as a background subagent.

**Tools.** read, glob, grep, edit, write, patch (only for GPT models), shell (with background
runs), webfetch, websearch (several providers), question, skill, subagent, and in V2
`execute`, "Code Mode": a sandboxed JavaScript that calls and combines tools, MCP tools
included, without their intermediate results filling the context. MCP tools are reached
through Code Mode by default in V2. Custom tools were TypeScript files in V1 and are plugins in
V2.

**Language servers (V1 only).** About 35 built-in servers, several downloaded automatically,
off by default in later V1 releases. After an edit, the file's errors (severity 1, at most 20)
are added to the tool's result with "LSP errors detected in this file, please fix:"; a write
adds errors from up to five other files. An experimental `lsp` tool offered definition,
references, hover, symbols and call hierarchy. Even the V1 docs warned that servers "can get
out of sync" and use a lot of memory.

**Formatters.** About 25 built in (prettier, biome, ruff, gofmt, rustfmt...), each used when
the project has it, run after every edit. Off by default.

**MCP and skills.** Local and remote servers with OAuth, MCP resources and server
instructions in V2. Skills are `SKILL.md` folders, also read from `.claude/skills` and
`.agents/skills`.

**Sessions.** `/undo` and `/redo` restore files from snapshots kept in a separate git object
store. Sessions can be exported, imported and forked. V1's `/share` made a public link on
opncd.ai, syncing the conversation to OpenCode's servers. Compaction in V2 summarizes the
conversation and keeps about 15,000 recent tokens, starts when less than 15% of the window is
free, writes the summary in the background about 60,000 tokens early to reuse the prompt
cache, and compacts and retries once when a provider says a request is too long. V1's `prune`
cut old tool output and broke the prompt cache. `/btw` asks a side question without adding it
to the history.

**Configuration.** `opencode.json(c)`, merged from managed (MDM), global and project files,
with `{env:VAR}` and `{file:path}` substitution. Instructions come from `AGENTS.md` (with
`CLAUDE.md` as a fallback), files nested deeper load when the agent reads there, and an
`instructions` list adds files, globs or URLs. V1 had `/init` to write an `AGENTS.md`. About 35
themes, custom themes in JSON, and keybinds with a `ctrl+x` leader.

**Plugins.** V1 plugins were JavaScript modules with hooks on events, tools, permissions, chat
parameters and compaction. V2 replaced them with a new API (`Plugin.define`) that V1 plugins
don't run under, adding terminal and desktop UI plugins.

**Elsewhere.** `opencode run` for scripts (NDJSON with `--format json`), `opencode acp` for
Zed and other ACP editors, a GitHub App and Action that answer `/opencode` in issue and PR
comments (V1 docs), `opencode stats`, `@file#20-45` attachments, `!` for a shell command in
the prompt, and pairing a phone with a QR code. The company sells hosted models: the Console
(formerly Zen) and OpenCode Go at $10 a month.

### What users say

They praise **model freedom** (a model per agent, local and open models, the cheap Go plan),
the **terminal UI** ("A tier TUI" on Hacker News), the **client/server design** that lets
them drive it from anywhere, and **readable source**.

They complain about **security**: permissive defaults, text-based shell filtering, "always"
approvals by prefix (approving `python3` approves any Python), the CVE, and no sandbox. A July
2026 post, "Stop using OpenCode", reached 420 points on Hacker News. They also complain about
**prompt-cache waste** (a system prompt that changed every turn, and pruning), **memory use**
(the most-reacted issue is a memory megathread; the terminal UI takes about 1 GB),
**churn** (V1 plugins broke and language servers went away in V2), and small things: Ctrl+C
quits instead of interrupting, there's no "never" in permission prompts, and a denial kills the
subagent. The most-wanted features are `/btw` (since added), expanding pasted text, `/goal`,
voice input, vim motions and a VS Code extension.

Comparisons with Claude Code usually find Claude Code more successful on tasks and more
polished, and OpenCode cheaper, more open, and better for model choice.

## Feature by feature

### What OpenCode had that Zwans lacked, and what this branch did about it

| OpenCode | Before this branch | Now |
|---|---|---|
| Language server errors after each edit (V1) | Linters and type checkers after edits, no language servers | **Added.** Errors on the changed lines first, then elsewhere in the file. Starting a server is judged by the permissions as a command |
| `lsp` tool: definition, references, hover, symbols | `Symbols` from tree-sitter, no type-aware navigation | **Added** as `Lsp`, read-only |
| Primary agents switched with Tab, each with its own tools, model and prompt | Agent types for subagents only | **Added** as `/agent` and `--agent`, in the terminal and the web UI |
| Agent `mode` (`primary`, `subagent`, `all`) and `permissions` | Neither | **Added.** An agent can only make the permissions stricter |
| `` !`cmd` `` in commands | No | **Added.** Arguments are shell-quoted, and a project's command asks first |
| Compact and retry when a request is too long | The turn failed | **Added**, once per turn, when nothing has streamed yet |
| `instructions` list of extra files and globs | No | **Added** (files and globs; not URLs) |
| `/init` writes `AGENTS.md` | No | **Added** as a command that comes with Zwans, which a file can replace |
| Agent and model switching in commands' front matter | No | Not done; see below |
| Formatters after edits | No | Not done; see below |
| models.dev catalog | A built-in model list with prices | Not done; see below |
| `{env:}` and `{file:}` in config | No | Not done |
| Export, import, fork, `/redo` | Replays as HTML, `/undo`, `/rewind`, resume | Not done |
| GitHub Action answering `/opencode` | `zwans run` works in CI; ship a session as a PR | Not done |
| Background compaction | Compaction at a threshold | Not done |
| Themes and keybinds | Light and dark themes in the web UI; none in the terminal | Not done |
| ACP for editors | No | Not done |
| Code Mode | Tool search and parallel calls | Not done |
| Phone app and pairing | Web UI on localhost | Not done |

### What Zwans already did

Read, search, edit and write tools; a shell with background commands; web search and fetch;
questions for the user; skills (also read from `.claude/skills`); MCP servers; subagents
with agent types in Markdown; custom commands with `$ARGUMENTS`; `AGENTS.md` and `CLAUDE.md`;
plan mode; undo and rewind from snapshots in a git store outside the project; compaction and
`/compact`; resuming sessions; `zwans run` for scripts; a web UI and a desktop app; local
models through Ollama, llama.cpp, vLLM and LM Studio; a repeated-call guard
(`repeats.py`) like V1's `doom_loop`, which tells the model rather than asking the user.

### What Zwans does better

- **A sandbox.** Commands can run in Docker, in Zwans's own Linux jail (9 to 29 times faster to
  start than Docker, at the same pass rate; see [findings.md](findings.md)), or under Seatbelt
  on macOS. OpenCode has none, and it is the most common complaint about it.
- **Permissions that judge what a command does**: a command is split into the simple commands
  it runs, and each is classified (reading, changing files, running code, the network), so
  `ls && rm -rf build` is a read and a delete. "Always" allows that exact call, not a prefix,
  so approving one `python3` command doesn't approve every script, and it isn't offered when
  the text doesn't show what runs. Defaults ask before anything changes. Language
  servers and command shell lines go through the same judgment, and a project's agent file
  can only tighten it.
- **Prompt caching measured, and kept.** Caching cut cost by 57% in the evals. Agent switches,
  plan mode and the like are notes added to the user's message rather than changes to the
  system prompt or tool list, so the cache holds; Zwans doesn't prune, the thing that broke
  OpenCode's cache.
- **Evals.** Suites from starter to expert, run against Claude Code and Codex, with a
  significance test and a lab notebook of what each change did. OpenCode publishes none.
- **Things OpenCode doesn't have:** `/loop` until a check passes, `/budget` spending caps,
  races between two models, rooms of agents talking, MCP Apps' interactive views, isolated
  subagents in copies of the folder, shipping a session as a pull request, self-contained HTML
  replays scrubbed of secrets (where V1's `/share` uploaded the conversation), handing a stuck
  local session to Claude, and tools for PDFs, notebooks, databases, data files, profiling,
  coverage, bisect, a browser and video.
- **Ctrl+C interrupts the turn** and keeps the conversation; it doesn't quit.

## What this branch added

Commits on `opencode-parity`:

1. **Language servers** (2f7c812). After a successful edit, Zwans asks the file's language
   server what it now reports and adds the errors to the edit's result, those on the changed
   lines first. Built in: basedpyright or pyright, `ruff server`, typescript-language-server,
   gopls, rust-analyzer and clangd, each set up so it doesn't run the project's code (no
   build scripts or proc macros, no automatic typings, no module downloads). Servers start
   through the session's executor, so Seatbelt confines them; Docker and the jail have none.
   The first start is judged by the permissions as a command: asked about once in ask mode,
   refused in read-only and plan mode, and shown in the conversation as a call "by Zwans".
   `lsp_servers` in the config adds, changes or turns off a server. The `Lsp` tool answers
   definition, references, hover, symbols, workspace symbols and diagnostics. Checked against
   real servers: ruff server reported an error 0.2 s after the edit, gopls in 0.8 s.
2. **Working as an agent, and shell lines in commands** (8b9efa5). `/agent reviewer` (or
   `--agent`, or the web UI's `/agent`) makes the session work as that type: its prompt is a
   note on each message, its model is used, and its `tools` and `permissions` are enforced by
   the policy, so the tool list and the prompt cache stay as they are. `mode: subagent` keeps a
   type out of `/agent`; `mode: primary` keeps it out of the Task tool. A command's
   `` !`cmd` `` runs when the command is used, with what you typed quoted for the shell, and a
   project's command asks before running anything, listing what it runs.
3. **Compact and retry, `instructions`, `/init`** (2aa1a71). A request the provider refuses as
   too long for the model's context is compacted and sent again, once, if nothing had streamed.
   `instructions = [...]` adds instruction files by path or glob. `/init` has the model read
   the project and write or improve its `AGENTS.md`.

## Beyond OpenCode

Ideas that use what Zwans has and OpenCode doesn't:

- **Measure language-server feedback.** Run the hard and expert suites with `lsp` on and off
  and see whether errors after each edit save steps or cost tokens. OpenCode added and then
  removed the feature without publishing a measurement either way. The Docker image now has
  pyright and typescript-language-server, so the evals can run in Docker too; it costs a
  paid run (or a free, weaker one on a local 30B model).
- **Language servers in the sandbox** (done). The Docker image installs pyright and
  typescript-language-server, Zwans looks for servers in the container, and the jail passes
  a server its input and shows the folders it runs from.
- **An `Lsp`-backed rename** (done). `Rename` with `line` applies the server's
  `textDocument/rename` edits, with the policy judging each file they change before
  anything is written.
- **Agents in races.** `zwans race --agent reviewer` against another agent type, judged by
  the same checks, to compare agent prompts the way races compare models.
- **A cache-aware background compaction.** OpenCode writes the summary early to reuse the
  prompt cache. Zwans's evals can measure whether that helps, and at what margin, before
  building it; [findings.md](findings.md) already shows compaction at the wrong threshold
  costs 2.5 times as much.

## What's left, and why

- **`agent`, `model` and `subagent` in a command's front matter.** Useful, but `/agent` and
  `/model` do the job in two steps, and running a command as a background subagent needs the
  Task tool's machinery outside a turn. Next in line.
- **Formatters after edits.** They reformat lines the model didn't touch, which makes diffs
  noisy and surprises the model on its next edit. A project that wants it can add a
  `post_tool` hook that runs its formatter.
- **models.dev.** Zwans's own model list carries prices and context sizes it relies on for
  budgets and compaction; fetching them from a third-party catalog at start would make those
  depend on the network. It could fill in unknown models only.
- **`{env:}` and `{file:}` in config.** Keys already come from the environment by name; nothing
  needed it yet.
- **Export, import, fork, `/redo`.** Replays cover sharing; fork and redo are small but touch
  the session store and checkpoints, and weren't the most valuable gap.
- **A GitHub Action.** `zwans run` works in CI as it is; an Action and app answering comments
  need a GitHub App, secrets and a published action, more than a code change.
- **Background compaction.** Worth measuring first (above).
- **Themes, keybinds, ACP, Code Mode, phone pairing.** Larger projects, each its own piece of
  work, and none touches how well the agent codes.
- **URLs in `instructions`.** Fetching instructions from the network at every start is a
  supply-chain risk; files and globs cover the use.
- **Auto-downloading language servers.** OpenCode downloads several; Zwans only uses servers
  already installed, and says how to install a missing one, so nothing is fetched and run
  without the user choosing it.

## Sources

OpenCode V2 docs (opencode.ai/docs: config, agents, permissions, tools, commands, compaction,
snapshots, skills, instructions, formatters, providers, plugins, migrate-v1, cli), V1 docs
(opencode.ai/v1/docs: lsp, github, share, tui), V1 source at tag v1.19.6
(`packages/opencode/src/tool/edit.ts`, `tool/write.ts`, `lsp/diagnostic.ts`), the repository
and its issues (#7410, #20695, #11176, #4283, #631, #39875), Hacker News threads
(items 47460525, 48978112, 44482504), wren.wtf's "Stop using OpenCode", NVD for
CVE-2026-22812, and comparisons by Composio, DataCamp and Builder.io. Some details couldn't be
confirmed: V2's exact launch date (12 to 16 October, by source), whether V2 still has sharing
or a GitHub Action, and the claims about telemetry.
