# Setup and configuration

Installing Zwans, giving it a credential, and every setting.

**On this page:** [From a checkout](#from-a-checkout) · [Install as a command](#install-as-a-command) · [Credentials](#credentials) · [Configuration](#configuration)

## From a checkout

```bash
conda create -n zwans python=3.12 -y
conda activate zwans
conda install -c conda-forge ripgrep -y
pip install -e ".[dev]"
```

On Windows, the Bash tool uses Git Bash, so Git for Windows must be installed.

## Install as a command

To use Zwans in any project, as you would Claude Code, install it as a tool with
[uv](https://docs.astral.sh/uv/). It gets its own environment, and `zwans` goes on your PATH:

```bash
cd web && npm ci && npm run build && cd ..   # the web UI, which goes into the install
uv tool install .                            # from this checkout
brew install ripgrep                         # Grep and Glob need rg: apt, winget or scoop elsewhere
```

After pulling changes, run `uv tool install --reinstall .` (and rebuild the UI first if it
changed). Skipping the UI build still installs everything else; `zwans serve` then shows a
note instead of the UI.

## Credentials

Set one credential, either as an environment variable, in a `.env` file in the folder you
run `zwans` from (copy `.env.example`), or in `~/.zwans/.env`, which works in every project.
A variable you set wins over both files, and the folder's `.env` over the one in `~/.zwans`.
Commands the agent runs never see these variables. Of Zwans's own settings, the folder's
`.env` may set only `ZWANS_AUTH`, `ZWANS_MODEL` and `ZWANS_EFFORT`; its other `ZWANS_*`
lines are ignored, with a warning, since a cloned project's `.env` could otherwise choose
Zwans's config file, shell or home, and so a program Zwans runs before asking. Put other
settings in `~/.zwans/config.toml`, `~/.zwans/.env` or the environment.

| `auth` setting | Variable | Billed to |
|---|---|---|
| `api_key` (default) | `ANTHROPIC_API_KEY` | Your Claude Console account, per token |
| `subscription` | `CLAUDE_CODE_OAUTH_TOKEN` (from `claude setup-token`) | Your Claude plan. Check Anthropic's terms before using a plan token outside Claude Code. |

## Configuration

`~/.zwans/config.toml` (or the file named by `ZWANS_CONFIG`), or the same names as `ZWANS_*`
environment variables:

| Setting | Default | Meaning |
|---|---|---|
| `model` | `claude-opus-5-6` | Model to call: a Claude model, or `<provider>/<model>` |
| `auth` | `api_key` | `api_key` or `subscription` |
| `effort` | `medium` | How much the model thinks: `low` to `max` |
| `max_tokens` | `64000` | Output limit per model call, thinking included |
| `max_steps` | `50` | Model calls allowed in one turn |
| `repeat_limit` | `3` | Tool calls in a turn that may repeat an earlier one, with the same result and nothing changed between, before the turn stops; `0` never stops one |
| `subagents` | `true` | Offer the `Task` tool |
| `todos` | `true` | Offer the `TodoWrite` tool |
| `interface` | `"lines"` | What plain `zwans` opens in a terminal: the chat, or `"full"` for the [full-screen interface](cli.md#full-screen) |
| `warm_up` | `true` | While you type a message, have a model on this machine load and read the prompt |
| `suggestions` | `true` | After a turn, suggest what to send next |
| `background_wake` | `true` | In the web UI, start a turn to tell the model when a background command finishes while none is running |
| `checkpoints` | `true` | Snapshot the workspace around each turn, so `/undo` can put files back |
| `web` | `true` | Offer web search and fetch: Claude's own, or `WebFetch` and `WebSearch` for other models |
| `web_search` | none | Where `WebSearch` searches: `provider = "brave"` or `"searxng"` with `url` |
| `image_generation` | none | The program `GenerateImage` runs to make a picture: its `command` and `timeout` |
| `multi_edit` | `true` | Offer the `MultiEdit` tool |
| `video` | `true` | Offer the `Video` and `MakeVideo` tools, when `ffmpeg` is installed |
| `browser` | `true` | Offer the `Browser` tool, when Playwright is installed |
| `diagnostics` | `true` | Offer the `Diagnostics` tool; a list of commands runs those instead of the checkers it finds |
| `lsp` | `true` | After each edit or shell command that changes source files, add what their language servers report; offer the `Lsp` tool |
| `lsp_servers` | none | Language servers to add, change or turn off, by name; see [Language servers](tools.md#language-servers) |
| `instructions` | none | More instruction files, by path or glob; see [Instruction files](extending.md#instruction-files) |
| `test_commands` | none | Commands for `RunTests` to run instead of the test runners it finds |
| `disabled_tools` | none | Tools not to offer, by name |
| `tools_on_demand` | `true` | Offer the everyday tools, and load the rest when the model asks |
| `always_tools` | none | Tools to offer from the start, by name, with `tools_on_demand` |
| `builtin_skills` | `true` | Offer the skills that come with Zwans, `debug` and `library` |
| `builtin_agents` | `true` | Offer the agent types that come with Zwans: `explore`, `reviewer` and `coder` |
| `subagent_max_steps` | `30` | Model calls allowed in one subagent's task |
| `subagent_model` | the session's | The model subagents run on, and the one that answers `WebFetch`'s questions about a page |
| `follow_through` | `2` local, `0` other | Times a turn sends the model back when its final reply only announced the next step, showed code without writing it, gave up on a call that never ran, was empty, or left a file it wrote not parsing |
| `titles` | `true` | After a session's first turn, ask a model for a few words to title it |
| `title_model` | Haiku for Claude, else the session's | The model that writes titles |
| `reviewer` | `true` | In `auto` mode, a model looks at each call the mode would ask about, and you're asked only about what it can't settle ([more](permissions.md#the-reviewer-in-auto-mode)) |
| `review_model` | Sonnet for Claude, else none | The model that reviews. A session on another model asks you about everything unless you name one |
| `handoff_model` | `claude-sonnet-5-6` | The model the web UI offers a stuck local session to hand its task to; unset never offers |
| `budget` | none | The most a session may cost, in dollars; `/budget` changes it for a session. It needs a model [with a known price](models.md#budgets-and-prices) |
| `study` | `true` | Offer `Study` and `GitHub`, for learning a topic first; only with `web` |
| `compact_at` | `200000` | Estimated context tokens that trigger a compaction |
| `keep_messages` | `8` | Recent messages kept word for word when compacting |
| `compact_model` | the session's | The model that writes the handoff notes when compacting |
| `prompt_cache` | `conversation` | What prompt caching covers: `conversation` (system prompt, tools and the conversation so far), `system` (system prompt and tools), or `off` |
| `shell` | found automatically | Path to bash |
| `executor` | `local` | Where commands run: `local`, `docker`, `jail` (Linux) or `seatbelt` (macOS) |
| `home` | `~/.zwans` | Where transcripts, saved sessions, saved tool output, and the policy file go |
| `mcp_servers` | none | MCP servers, by name; see [MCP servers](extending.md#mcp-servers) |
| `providers` | built-in ones | OpenAI-compatible servers for other models, by name; see [Other models](models.md#other-models-local-open-source-rented) |

A setting that isn't valid, or a file `ZWANS_CONFIG` names that doesn't exist, stops Zwans
with a message naming the file or variable to fix.
