# Zwans

An open-source coding agent, built from scratch. Give it a task, and it reads the project,
makes the change, runs the tests, and asks before anything risky. It works with Claude or
with models running on your own computer, in the terminal, a web UI or a Mac app.

![Zwans fixing a failing test: it runs the tests, finds the bug, asks before the edit with a diff, and passes](docs/screenshots/demo.gif)

*The built-in demo. The model's replies are scripted, so it's free and needs no key; the
tools really run.*

## Try it

You need Python 3.12, Node, [uv](https://docs.astral.sh/uv/) and
[ripgrep](https://github.com/BurntSushi/ripgrep).

```bash
git clone https://github.com/SailmanSeeulater/zwans && cd zwans
cd web && npm ci && npm run build && cd ..
uv tool install .
zwans serve            # open the link it prints, then "Watch the demo"
```

For real work, set `ANTHROPIC_API_KEY`, or [use a local model](docs/models.md) for free. Then:

```bash
zwans                                                   # chat in the current folder
zwans tui                                               # the same, full screen
zwans run "make the tests pass" -w path/to/project      # one task
```

More in [Setup](docs/setup.md).

## What it does

- **Asks first.** Every tool call is allowed, refused or put to you, by [rules you can
  write](docs/permissions.md). Commands can run in Docker, in Seatbelt on macOS, or in
  Zwans's own [Rust jail](runtime/README.md) on Linux. In `auto` mode a [second
  model](docs/permissions.md#the-reviewer-in-auto-mode) looks at risky calls before you're asked.
- **Can be undone.** Checkpoints, [undo, rewind and forks](docs/sessions.md) cover both the
  files and the conversation.
- **Runs on its own.** [Scheduled runs](docs/sessions.md#scheduled-runs) stop when they need
  your OK, and carry on once you answer. `zwans run --output json` gives
  [scripts](docs/cli.md#json-output) the result.
- **Sees a pull request through.** It can open one, then [follow
  it](docs/sessions.md#following-a-pull-request): fix what CI and reviewers find, test, push.
- **Shows its work.** The [web UI](docs/web-ui.md) and the [full-screen
  terminal](docs/cli.md) have every diff, what's in the model's context, and the cost.
- **Connects.** [Over 50 built-in tools](docs/tools.md), plus
  [MCP servers (sign-in included), hooks, skills and LangGraph](docs/extending.md).
- **Runs several agents.** [Subagents, races between two models, and rooms](docs/agents.md)
  where agents talk to each other.

![The full-screen terminal asking before an edit, with the diff](docs/screenshots/tui.png)

![A session with Under the hood in the side pane: what's in context and what each model call cost](docs/screenshots/session.png)

## How it works

```mermaid
flowchart TD
  UI["Terminal, web UI, Mac app"] <-->|events| Loop["Agent loop"]
  Model["Claude or a local model"] <--> Loop
  Loop -->|tool call| Policy["Policy: allow, ask or deny"]
  Policy -->|deny| Loop
  Policy -->|ask| You["You"]
  Policy -->|allow| Tools["Tools, MCP servers, commands"]
  You -->|yes| Tools
  Tools -->|results| Loop
```

The model decides what to try; ordinary code decides what's allowed, refused or asked about.
In `auto` mode a second model, which sees only what you typed and the call, can answer some
of those questions for you. The loop sends out one
stream of typed events, and the terminal, the web UI, the saved transcript and the evals all
read that same stream.

The backend is Python (FastAPI, WebSockets, Pydantic, SQLite), the web UI is Next.js and
TypeScript, the Mac app is Electron, and the jail is Rust.

## How well it works

Zwans comes with its own benchmark: 72 tasks in five suites, with hidden tests. Claude Code
and Codex can run the same tasks, for comparison.

| Question | Result |
|---|---|
| Against Claude Code, on the same model? | Both passed all 27 starter tasks. Zwans was faster, at 19 to 22 seconds an attempt against 31, but not cheaper: $0.07 to $0.12 across four runs, against $0.08. The suite is easy, each Zwans run had one attempt per task to Claude Code's three, and the first ran with 8 tools (files, search, shell, to-dos, subagents), not its full set. Permission prompts were off for both. |
| Does prompt caching pay? | It cut the cost per attempt by 57%, on 12 hard tasks run six times each with Haiku 5.5. |
| Is the jail faster than Docker? | It starts in 4 ms, against 37.5 ms for `docker exec`, at the same pass rate. |

The method, the transcripts and what didn't work are in [docs/findings.md](docs/findings.md).
Behind the code are over 2,500 Python tests and 280 web tests, run on Linux and Windows.

![The evals leaderboard: pass rate against cost per attempt](docs/screenshots/leaderboard.png)

## How it was built

Zwans began in October 2026 with a [written plan](SPEC.md), built in phases that each end in
a "Done when". It was built with AI coding tools, mainly Claude Code, which is credited as
co-author on most commits.

Three things that broke, and what they changed:

- **An approval could reach the wrong command.** Approvals of scheduled runs were matched to
  calls by id, and a test showed that a model reusing an id got the next command approved too.
  An approval now ends before the next model call. *Never treat a model's output as a unique
  key in a security decision.*
- **Compaction made long tasks worse.** With too low a limit, the agent kept summarizing files
  and reading them again, at 2.5 times the cost. *Leave room for everything one task needs.*
- **One good run meant nothing.** The same setup differed by 11 points between runs.
  *Comparisons are now repeated, with a 95% interval.*

## Documentation

| | |
|---|---|
| [Setup and configuration](docs/setup.md) | Installing, credentials, every setting |
| [In the terminal](docs/cli.md) | Commands, the chat, goals and plan mode |
| [Web UI and desktop app](docs/web-ui.md) | The pages, the side pane, themes |
| [Models](docs/models.md) | Claude, local, open-source and rented models |
| [Permissions and sandboxes](docs/permissions.md) | Modes, rules, Docker, jail, Seatbelt |
| [Security model](docs/security.md) | What this protects against, and what it doesn't |
| [Sessions](docs/sessions.md) | Undo, forks, replays, pull requests, schedules |
| [Several agents](docs/agents.md) | Subagents, rooms, races |
| [Tools](docs/tools.md) | Everything the model can use |
| [Extending Zwans](docs/extending.md) | Hooks, skills, MCP, commands, LangGraph |
| [Evals](docs/evals.md) | Running the benchmark |
| [Compared with OpenCode](docs/opencode.md) | Feature by feature |

## Development

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
ZWANS_LIVE_TESTS=1 pytest -s tests/test_example.py   # also run against the real API
cd web && npm run lint && npm run typecheck && npm test && npm run build
```

## License

[MIT](LICENSE)
