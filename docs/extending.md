# Extending Zwans

Hooks, skills, MCP servers, your own commands and instructions, and LangGraph.

**On this page:** [Hooks](#hooks) · [Skills](#skills) · [MCP servers](#mcp-servers) · [MCP Apps](#mcp-apps) · [Your own commands](#your-own-commands) · [Instruction files](#instruction-files) · [In a LangGraph workflow](#in-a-langgraph-workflow)

## Hooks

A hook is your own command that runs before a tool call, after one, or when the model is
about to finish. Hooks go in a policy file, next to the rules:

```toml
[[hooks]]
event = "pre_tool"                         # pre_tool, post_tool or stop
tools = "Bash"                             # a glob of tool names; all tools when left out
command = "python3 ~/.zwans/hooks/no_push.py"
timeout = 30                               # seconds, 60 by default
```

The hook runs in the workspace folder, with `sh` (Git Bash on Windows, as the Bash tool
uses), and reads a JSON object on stdin: `event`,
`workspace`, and for tool hooks `tool` and `args` (post_tool adds `output` and `is_error`;
stop has `stop_reason`, `message` and `changed`). Exit 0 to let things carry on. A non-zero
exit blocks a pre_tool call, adds to a post_tool call's result, or keeps a stop hook's turn
going, and in each case the model reads what the hook printed (stderr, or stdout when that's
empty). A hook that crashes or times out counts as non-zero, so a broken pre_tool hook
blocks calls.

A stop hook takes two more settings. `max_blocks = 3` lets it send the model back at most
three times in a turn; after that it's still run and shown, but the turn ends, so a check the
model can't satisfy doesn't use model calls up to the step limit. `when = "changed"` runs it
only after a turn that ran a tool that can change files (`changed` in its JSON), so a
question answered by reading doesn't run your tests. This one keeps pushing in your hands:

```python
import json, sys
call = json.load(sys.stdin)
if "git push" in call["args"].get("command", ""):
    print("Pushing is for the user to do. Commit, then say the branch is ready.", file=sys.stderr)
    sys.exit(1)
```

A project's hooks run code on your machine, so like its allow rules they apply only once you
trust its policy file.

## Skills

A skill is a folder with a `SKILL.md`, in `~/.zwans/skills/`, a project's `.zwans/skills/`,
or a project's `.claude/skills/`, so skills written for Claude Code work as they are:

```markdown
---
name: release-notes
description: Write release notes from the git log. Use when asked for a changelog.
---
(the instructions, as long as they need to be)
```

Only the names and descriptions go in the system prompt. The model loads a skill's
instructions with the `Skill` tool when a task matches, and any other file in its folder the
same way. A project's skill replaces the user's skill of the same name, and one in
`.zwans/skills/` replaces one in `.claude/skills/`. Typing `/<skill> <task>` sends a skill's
instructions with the task, which works with a model that doesn't load skills on its own.

A small model mostly doesn't: shown only the descriptions, `qwen3.5:4b` loaded a skill in
none of 8 tasks one covered. Told beside the message which one to load, it did in all 8. So a
`SKILL.md`, or another `.md` file in its folder, can say which messages it's for:

```markdown
---
when: write|draft|update ... release notes|changelog
---
```

The message has to have those words in that order in one sentence, with `|` between words that
will do as well and `...` between one and the next. Zwans then names the file to the model,
once.

Two come with Zwans. `library` is a shelf of guides for making things well: a website, an app
screen, a resume, finding an open source project or a skill, and where the best sources are on
deployment, GitHub, Java, Python, databases, security, writing, design, 3D and video. Its
`SKILL.md` is only an index, so a guide costs nothing until a task needs it. To add your own,
make a skill with the same layout in `~/.zwans/skills/`. What the guides change is measured in
[evals/library](../evals/library/README.md).

The other is `debug`, for a failing test, an error or wrong output. It works like a
detective. It reproduces the failure, then traces the bad value back step by step to where
it went wrong, checking each step instead of assuming it. It tests one idea at a time,
using `History` and `Bisect` when the code used to work. It proves the cause before
changing code, then fixes it there rather than the symptom. It ends with the chain from the
symptom to the cause.

A skill of your own with the same name replaces either, and `builtin_skills = false` leaves
both out.

## MCP servers

Tools from [MCP](https://modelcontextprotocol.io) servers, over stdio or streamable HTTP, go
in `~/.zwans/config.toml`:

```toml
[mcp_servers.nextix]
command = "nextix"
args = ["mcp"]

[mcp_servers.docs]
url = "https://example.com/mcp"
headers = { Authorization = "Bearer ${DOCS_TOKEN}" }
```

`${NAME}` is filled in from the environment or `.env`, so tokens stay out of the file. A
server doesn't inherit Zwans's own API keys, so give one that needs a key its own `env`, as in
`env = { OPENAI_API_KEY = "${OPENAI_API_KEY}" }`. Each
tool is called `mcp__<server>__<tool>` and goes through the policy like any other: tools the
server marks read-only run without asking, and the rest ask, in `auto` mode too, since they
reach whatever the server does. A server that won't start is skipped with a warning. Its
stderr goes to `~/.zwans/mcp-logs/<server>.log`. The `instructions` a server sends when it
starts (when and how to use its tools) go in the system prompt, marked as that server's, up
to 2,000 characters each; small local models rarely work out when a tool applies from its
name alone. MCP tools are always offered, never left for `ToolSearch` to load.

`zwans mcp` checks them: it starts each server, lists its tools with a ✎ on the ones that
can change things (and so ask), and says why one didn't start and where its log is. MCP
servers come only from your own config, never from a project's files, since starting one
runs its command.

**Signing in.** Some servers with a `url` need you to sign in first. `zwans mcp` and new
sessions say which; `zwans mcp login docs` opens your browser to do it, and the web UI has a
*Sign in* button under *Activity*. Zwans never opens a browser otherwise, and refreshes the
sign-in as it runs out. `zwans mcp logout docs` forgets it. A chat already open in the
terminal uses a server that hadn't started only once it's reopened (`zwans --resume`). The
browser has to be on the computer Zwans runs on.

Zwans registers itself with the sign-in service where that's allowed. It publishes no client
ID metadata document, so where only that, or neither, is accepted, register a client there
yourself:

```toml
[mcp_servers.docs.oauth]
client_id = "..."
client_secret = "${DOCS_SECRET}"     # only if it came with one
issuer = "https://auth.example.com"  # who it's registered with; it's sent nowhere else
callback_port = 8976                 # only if you had to register http://127.0.0.1:8976/callback
```

A server given an `Authorization` header in the config is sent that, and is never signed in to.

[Zands](https://github.com/SailmanSeeulater/Zands), a local news index, is one such server:
news search, today's digest, and live data (weather, currencies, holidays, papers) from free
public APIs. Its `call_api` fetches any public URL, so it asks each time; an `allow` rule for
it would let a prompt-injected model send what it read to any address without asking.

```toml
[mcp_servers.zands]
command = "uv"
args = ["--directory", "/path/to/Zands", "run", "--quiet", "zands", "mcp"]
```

## MCP Apps

A tool from an MCP server can show its result as an interactive view, such as a chart, a
dashboard or a form, right under the call in the web UI. Zwans hosts
[MCP Apps](https://modelcontextprotocol.io/docs/extensions/apps), the extension both Claude and
ChatGPT support, so any server that has views works without changes. The model still gets only
the tool's text; the view is for you.

- **Sandboxed.** The view is the server's HTML, in an iframe allowed to run scripts and nothing
  else: it has no origin of its own, so no cookies, storage or Zwans API, and its Content
  Security Policy lets it load only from the origins its server declared (by default, nothing
  from the network). Of the device permissions a view can ask for, only writing to the
  clipboard is granted.
- **Same policy.** When the view calls a tool on its server (a button that loads more data,
  say), the call shows in the conversation, marked "from its view", and goes through the
  policy and `pre_tool` hooks like the model's calls: it asks first unless the tool is
  read-only. A view can call only its own server, and only tools open to views. Tools a
  server marks as only for views aren't offered to the model.
- **You send.** What a view wants to tell the model lands in the composer, for you to edit
  and send or not.
- It follows the theme, light or dark, as you switch.

To try it, [examples/mcp_apps_chart.py](../examples/mcp_apps_chart.py) is a small server, plain
Python, with a bar chart view:

```toml
[mcp_servers.chart]
command = "python3"
args = ["/path/to/zwans/examples/mcp_apps_chart.py"]
```

Then ask for a chart in the web UI. The terminal shows the tool's text, as before.

## Your own commands

A Markdown file in `.zwans/commands/` becomes a slash command in that project, and one in
`~/.zwans/commands/` works in every project; the project's wins when both have the same
name. `review.md` is `/review`: typing `/review src/app.py` sends the file's text, with
what follows the name put in for `$ARGUMENTS`, or its words for `$1`, `$2` and so on. With
neither in the file, what you typed goes after its text. Commands show in `/help` and Tab
completes them in the terminal, and in the web UI's `/` menu, marked as the project's or
yours. Files are read again each time, so an edit works at once.

```markdown
---
description: Fix what the linter reports
args: [path]
loop: ruff check .
rounds: 6
---
Fix everything `ruff check $ARGUMENTS` reports, without changing behaviour.
```

The header is optional. `description` and `args` show in the menus (without a description,
the first line is used). With `loop`, the command runs as `/loop` does, up to `rounds` turns;
`fresh: true` makes it run as `/loop fresh`.
A `loop` check in a project's file is a command that came with the folder, so Zwans asks
before running it, in the terminal or the web UI, and remembers the answer for that file
as it is: a change to the file asks again. Your own files in `~/.zwans/commands` aren't
asked about. A file can't take the name of one of Zwans's own commands.

A command can put a shell command's output in its text, as OpenCode's do: !`...` is
replaced with what the command printed, run in the workspace when you use it, before
anything is sent. Inside one, `$ARGUMENTS` and `$1`... are quoted for the shell, so what
you type after the name is always an argument, never another command. A failing command
adds a line saying so, and one still running after 60 seconds is stopped.

```markdown
---
description: Review what's changed
---
Review this change for bugs, then say what you'd test:

!`git diff --stat`

!`git diff -- $ARGUMENTS`
```

A project's command that runs something, whether a `loop` check or a !`...` command, is
asked about first, as above, and the question lists what it runs. These commands run because
you used the command, not because the model asked, so the permissions don't judge them.
An `@path` in a command's text brings in that file in the terminal, as it does in a message.

Three more header keys say how the command's turn runs:

```markdown
---
description: Review the change for bugs
agent: reviewer
model: claude-haiku-5-5
---
Review this change for bugs: !`git diff`
```

- `agent: <name>` runs the turn as that [agent type](agents.md#working-as-an-agent), with its
  instructions, tools, permissions and model, as if you'd typed `/agent <name>` first.
- `model: <name>` runs the turn on that model, as `/model` would.
- `subagent: true` hands the text to a [subagent](agents.md#subagents) instead, through the Task
  tool's machinery: a fresh context, the session's permissions and hooks, and with `agent`,
  that agent type (which must be one for subagents). Its work shows as a Task call marked
  "by Zwans", and its report goes to the model with your next message, so the conversation
  only gets the conclusion. In the web UI it works in the background, shown above the
  message box, and you can keep working meanwhile. In the terminal it runs in the
  foreground, since the chat can't print a subagent's work or ask its permission questions
  while you type; Ctrl+C stops it. It needs `subagents = true`, and a chat has none. A
  command loops or runs as a subagent, not both.

After an `agent` or `model` command's turn, the session goes back to its own agent and model.
The web UI's `/` menu shows how each such command runs.

Every [skill](#skills) is a command too: `/debug pytest fails on the export` sends the
`debug` skill's instructions with the task, for a model that wouldn't load the skill by
itself. A command file of the same name wins over a skill.

## Instruction files

Standing instructions go in `~/.zwans/ZWANS.md` for all projects, and for one project in
its folder's `ZWANS.md`, `CLAUDE.md` or `AGENTS.md`, so a repository set up for Claude Code
or another agent works as it is. They're added to the system prompt when a session starts:
the user's first, then the project's in the order `AGENTS.md`, `CLAUDE.md`, `ZWANS.md`, since
the later one wins where two disagree. A file that's a link to another, or says the same
thing, is read once.

A line that is only `@path/to/file.md` brings in that file, as in Claude Code: a `CLAUDE.md`
that says `@AGENTS.md` is `AGENTS.md`. Only files inside the project are brought in.

More files can be named in the config's `instructions`, by path or glob, as in OpenCode.
A relative one counts from the project's folder; one from `~` or `/` is taken as it is.
They come after the project's own files, each glob's matches in name order, up to 20 files:

```toml
instructions = ["docs/guidelines.md", ".cursor/rules/*.mdc", "~/team/review-rules.md"]
```

`/init` has the model write the project's `AGENTS.md`, or improve the instruction file
that's already there. It reads the README, the build files, CI and some typical code first,
then writes down the exact commands to build, test and lint, how the code is laid out, and
the conventions a newcomer would get wrong, all checked in the code, in under 150 lines.
Words after it say what else to cover: `/init mention the release steps`. It's a command
like your own, so a `.zwans/commands/init.md` replaces it.

## In a LangGraph workflow

[LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) is a runtime for
long-running workflows: a graph of steps over shared state, saved after each step, so a run
can pause for a person and resume after a restart. Zwans has its own loop and doesn't run on
it, but a workflow built there can hand a step to Zwans. It's optional:
`pip install 'zwans[langgraph]'`.

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from zwans.graphs import ZwansState, node


def approval(state: ZwansState) -> dict:
    if not interrupt({"approve": state["messages"][-1].text}):  # pauses the run here
        raise RuntimeError("Not approved.")
    return {}


builder = StateGraph(ZwansState)
builder.add_node("approval", approval)
builder.add_node("code", node("path/to/project", mode="auto"))  # one Zwans turn
builder.add_edge(START, "approval")
builder.add_edge("approval", "code")
builder.add_edge("code", END)
graph = builder.compile(checkpointer=InMemorySaver())

thread = {"configurable": {"thread_id": "fix-dates"}}
await graph.ainvoke({"messages": [{"role": "user", "content": "Fix the date parsing."}]}, thread)
done = await graph.ainvoke(Command(resume=True), thread)  # approved: Zwans does the work
print(done["messages"][-1].content)
```

`node(workspace)` sends the state's last message to Zwans as the prompt (or what
`prompt=lambda state: ...` builds) and adds the reply to the messages. `agent(workspace)` is
the same turn as a workflow of its own, from LangGraph's functional API:
`await agent("path/to/project", checkpointer=...).ainvoke("Fix the date parsing.", thread)`
returns the reply. Both run async only (`ainvoke`, `astream`).

Each turn is an ordinary Zwans turn, with your config, policy, sandbox and tools, saved as a
session you can open with `zwans --resume`. A LangGraph thread keeps to one Zwans session, so
its next step carries on with what Zwans already did; its id is in the state as
`zwans_session` (give two nodes a `key` each for a session apiece). Zwans's events go to the
custom stream, as `{"zwans": {...}}` with `stream_mode="custom"`, and the reply message's
`response_metadata` says why the turn stopped and what it cost.

Two limits. Nobody is there to approve a tool call, so what the policy would ask about is
refused unless you pass `mode="auto"`; pause the graph before the node, as above, to approve
the step as a whole. And a turn isn't split into LangGraph steps: if the process dies during
one, LangGraph runs the node again and its prompt is sent again, to the same Zwans session
when the thread already had one.
