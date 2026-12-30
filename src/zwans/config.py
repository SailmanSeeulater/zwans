"""Settings from ~/.zwans/config.toml, overridden by ZWANS_* environment variables.
ZWANS_CONFIG names a different config file.

Credentials come only from environment variables, a .env file in the folder you run zwans
from, or ~/.zwans/.env, never from the config file. They use the same variables as NexTix:
ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN.
"""

import os
import sys
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_core import ErrorDetails

from zwans import key_vars
from zwans.lsp.servers import BUILT_IN

type AuthMode = Literal["api_key", "subscription"]
type Effort = Literal["low", "medium", "high", "xhigh", "max"]
# What prompt caching covers: the system prompt and tools plus the conversation so far, only
# the system prompt and tools, or nothing (to measure what caching saves)
type PromptCache = Literal["conversation", "system", "off"]

ZWANS_HOME = Path.home() / ".zwans"
DEFAULT_CONFIG_PATH = ZWANS_HOME / "config.toml"

CREDENTIAL_VARS: dict[AuthMode, str] = {
    "api_key": "ANTHROPIC_API_KEY",
    "subscription": "CLAUDE_CODE_OAUTH_TOKEN",
}

CREDENTIAL_HINTS: dict[AuthMode, str] = {
    "api_key": "Create a key in the Claude Console, then set it in the environment, a .env "
    "file in this folder, or ~/.zwans/.env.",
    "subscription": "Create one with `claude setup-token`, then set it in the environment, a "
    ".env file in this folder, or ~/.zwans/.env.",
}


class ConfigError(Exception):
    pass


class McpOAuthConfig(BaseModel):
    """A client you registered yourself with the service an MCP server signs people in
    through, for one that doesn't let Zwans register itself; see mcp/oauth.py."""

    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(min_length=1)
    client_secret: str = ""  # as "${NAME}", if it came with one
    # Who the client is registered with. It's sent nowhere else, whatever the server says.
    issuer: str | None = None
    # For a service that takes only the exact address registered: http://127.0.0.1:<port>/callback
    callback_port: int = Field(default=0, ge=0, le=65535)  # 0 is any free one


class McpServerConfig(BaseModel):
    """One MCP server; see mcp/tools.py."""

    model_config = ConfigDict(extra="forbid")

    command: str | None = None  # a program to start, talking over stdio
    args: list[str] = []
    env: dict[str, str] = {}
    url: str | None = None  # or a server to reach over streamable HTTP
    headers: dict[str, str] = {}
    oauth: McpOAuthConfig | None = None  # for a url whose sign-in needs a client of your own
    timeout: float = Field(default=120, gt=0)  # seconds a tool call may take

    @model_validator(mode="after")
    def _one_transport(self) -> Self:
        if (self.command is None) == (self.url is None):
            raise ValueError("set either command (for stdio) or url (for HTTP), not both")
        if self.oauth is not None and self.url is None:
            raise ValueError("oauth is for a server with a url")
        return self


class ProviderConfig(BaseModel):
    """A server with an OpenAI-compatible API, for models other than Claude; see
    providers/catalog.py. Its models are named "<provider>/<model>", as "ollama/qwen3:8b"."""

    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None  # as "http://localhost:11434/v1"; known for the built-in ones
    api_key_env: str | None = None  # the environment variable that holds its key, if it needs one
    headers: dict[str, str] = {}
    models: list[str] = []  # offered by /model and the web UI, besides what the server lists
    context_window: int | None = Field(default=None, gt=0)  # compacts before filling it
    max_tokens: int | None = Field(default=None, gt=0)  # per reply; left to the server if unset
    reasoning_effort: bool | None = None  # send `effort` as reasoning_effort
    # Dollars per million input and output tokens, by model ID, to show what a session costs
    prices: dict[str, tuple[float, float]] = {}


class WebSearchConfig(BaseModel):
    """Where the WebSearch tool looks things up, for models whose provider has no search of
    its own: Brave's search API, or a SearXNG server you run."""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["brave", "searxng"]
    url: str | None = None  # the SearXNG server's address, as "http://localhost:8888"
    api_key_env: str = "BRAVE_API_KEY"  # the environment variable that holds Brave's key

    @model_validator(mode="after")
    def _searxng_has_an_address(self) -> Self:
        if self.provider == "searxng" and not self.url:
            raise ValueError("searxng needs url, the address of your SearXNG server")
        return self


class ImageGenerationConfig(BaseModel):
    """The program the GenerateImage tool runs to make a picture (see
    tools/image_generation.py). Zwans generates nothing itself, and neither does Claude."""

    model_config = ConfigDict(extra="forbid")

    # The program and its arguments, one to an item. {prompt}, {width}, {height}, {seed} and
    # {output} are filled in for each picture; {output} is where it must write a PNG, JPEG or
    # WebP file. No shell reads it, so the prompt is always one argument.
    command: list[str] = Field(min_length=1)
    timeout: float = Field(default=600.0, gt=0)  # seconds one picture may take

    @model_validator(mode="after")
    def _command_takes_a_prompt_and_says_where_to_write(self) -> Self:
        for needed in ("{prompt}", "{output}"):
            if not any(needed in part for part in self.command):
                raise ValueError(f"command needs {needed} among its arguments")
        return self


class LspServerConfig(BaseModel):
    """A language server to use, or a change to a built-in one of the same name; see
    lsp/servers.py."""

    model_config = ConfigDict(extra="forbid")

    command: list[str] = []  # the program and its arguments, as ["pyright-langserver", "--stdio"]
    extensions: list[str] = []  # the files it's for, as [".py", ".pyi"]
    roots: list[str] = []  # files that mark a project's folder, as ["pyproject.toml"]
    initialization: dict[str, Any] = {}  # the server's initializationOptions
    settings: dict[str, Any] = {}  # its answers to workspace/configuration, by section
    disabled: bool = False  # leave out the built-in server of this name


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = "claude-opus-5-6"
    auth: AuthMode = "api_key"
    effort: Effort = "medium"  # how much the model thinks; the main cost and latency control
    max_tokens: int = 64_000  # per model call, thinking included
    max_steps: int = 50  # model calls allowed in one turn
    # Tool calls in a turn that may repeat an earlier one, with the same result and nothing
    # changed between, before the turn stops (repeats.py). 0 never stops one.
    repeat_limit: int = Field(default=3, ge=0)
    subagents: bool = True  # offer the Task tool
    checkpoints: bool = True  # snapshot the workspace before each turn, so /undo works
    todos: bool = True  # offer TodoWrite, a checklist the model keeps for long tasks
    # What plain `zwans` opens in a terminal: "lines", a chat that scrolls by, or "full", the
    # full-screen interface that `zwans tui` opens (cli/tui).
    interface: Literal["lines", "full"] = "lines"
    warm_up: bool = True  # get a local model ready while a message is being typed
    suggestions: bool = True  # after a turn, offer next prompts to send (suggestions.py)
    # In the web UI, when a background command finishes while no turn is running, start one
    # to tell the model (server/live.py). Otherwise it's told with the next prompt.
    background_wake: bool = True
    # After a session's first turn, ask a model for a few words to title it (titles.py).
    titles: bool = True
    # The model that writes titles. Unset: Haiku for a Claude session, else the session's own.
    title_model: str | None = None
    # In auto mode, have a model look at each call the mode would ask about, and ask only about
    # those it can't settle (reviewer.py). What a rule asks about is always asked.
    reviewer: bool = True
    # The model that reviews. Unset: Sonnet for a Claude session, and none for any other, which
    # asks about everything: a small model let through what it shouldn't (evals/reviewer).
    review_model: str | None = None
    # The model a session on a local model can hand its task to when it gets stuck: the web
    # UI offers it, and nothing is sent until the person says so. None never offers.
    handoff_model: str | None = "claude-sonnet-5-6"
    # The most a session may cost, in dollars; turns stop before the call that would go on
    # past it. /budget changes it for a session. None is no cap.
    budget: float | None = None
    # Offer web search and fetch. The Claude API runs its own (see web.py); other models get
    # WebFetch, and WebSearch when web_search says where to search (see tools/web_local.py).
    web: bool = True
    # The Study tool, for learning a topic before working on it (study.py), and GitHub, for
    # reading public repositories. Only with `web`.
    study: bool = True
    web_search: WebSearchConfig | None = None
    # Offer GenerateImage, which makes a picture with the program this names. None doesn't.
    image_generation: ImageGenerationConfig | None = None
    multi_edit: bool = True  # offer MultiEdit, several replacements in one call
    video: bool = True  # offer Video, frames and a transcript, when ffmpeg is installed
    browser: bool = True  # offer Browser when Playwright is installed (zwans[browser])
    # Offer Diagnostics, which runs the project's linters and type checkers: true finds them
    # from the project's files, and a list of commands runs those instead.
    diagnostics: bool | list[str] = True
    # After an edit, ask the file's language server what's now wrong with it, and tell the
    # model with the edit's result; also offer the Lsp tool (lsp/). lsp_servers adds servers
    # or changes the built-in ones, by name.
    lsp: bool = True
    lsp_servers: dict[str, LspServerConfig] = {}
    # More instruction files for the system prompt, by path or glob from the project's
    # folder, as ["docs/guidelines.md", ".cursor/rules/*.mdc"] (context/instructions.py).
    instructions: list[str] = []
    # Commands for RunTests to run instead of the test runners it finds.
    test_commands: list[str] = []
    # Tools not to offer, by name, as ["Python", "Memory"]: for a model that does better
    # with fewer, or a project where one doesn't belong.
    disabled_tools: list[str] = []
    # Offer only the everyday tools from the start, and load the rest when the model asks
    # (tools/on_demand.py). always_tools adds to the everyday ones, by name.
    tools_on_demand: bool = True
    always_tools: list[str] = []
    # Offer the skills that come with Zwans (src/zwans/skills/), such as debug. A skill of
    # the same name in ~/.zwans/skills or the project replaces one.
    builtin_skills: bool = True
    builtin_agents: bool = True  # offer the agent types that come with Zwans
    subagent_max_steps: int = 30  # model calls allowed in one subagent's task
    # The model subagents run on, as "claude-haiku-5-5": a cheaper one for searches and
    # legwork, while the session's model keeps the judgment. Unset, they use the session's.
    # It also reads pages to answer the questions WebFetch is given.
    subagent_model: str | None = None
    # How many times a turn may send the model back when its final reply says what it will
    # do next, or only shows the code, without having done it (see followthrough.py). Unset,
    # that's 2 for a model on a local server, where small models stop early and another
    # call costs nothing, and 0 for every other model.
    follow_through: int | None = Field(default=None, ge=0, le=10)
    compact_at: int = 200_000  # estimated context tokens that trigger a compaction
    keep_messages: int = 8  # recent messages kept word for word when compacting
    compact_model: str | None = None  # writes the handoff notes; unset, the session's model
    prompt_cache: PromptCache = "conversation"
    shell: str | None = None  # path to bash; found automatically when unset
    # Where commands run: on this machine, in a Docker container (executor/docker.py), or in
    # zwans-jail, Zwans's own sandbox (executor/jail.py, Linux only),
    # or under Seatbelt, the sandbox built into macOS (executor/seatbelt.py)
    executor: Literal["local", "docker", "jail", "seatbelt"] = "local"
    home: Path = ZWANS_HOME  # transcripts, saved sessions, and saved tool output live here
    mcp_servers: dict[str, McpServerConfig] = {}  # tools from MCP servers, by server name
    providers: dict[str, ProviderConfig] = {}  # OpenAI-compatible servers, by name

    @model_validator(mode="after")
    def _lsp_servers_complete(self) -> Self:
        known = {spec.name for spec in BUILT_IN}
        for name, entry in self.lsp_servers.items():
            if (
                name not in known
                and not entry.disabled
                and not (entry.command and entry.extensions)
            ):
                raise ValueError(
                    f"lsp_servers.{name} needs command and extensions, since no built-in "
                    "server has that name"
                )
        return self


@dataclass(frozen=True)
class Credential:
    mode: AuthMode
    token: str = field(repr=False)  # keeps the secret out of logs and tracebacks


def load_config(path: Path = DEFAULT_CONFIG_PATH, env: Mapping[str, str] = os.environ) -> Config:
    """Raises ConfigError, naming the file or variable, when a setting isn't valid."""
    data: dict[str, Any] = {}
    if path.exists():
        with path.open("rb") as f:
            try:
                data = tomllib.load(f)
            except tomllib.TOMLDecodeError as exc:
                raise ConfigError(f"{path} isn't valid TOML: {exc}") from exc
    from_env: set[str] = set()
    for name in Config.model_fields:
        value = env.get(f"ZWANS_{name.upper()}")
        if value is not None:
            data[name] = value
            from_env.add(name)
    try:
        config = Config.model_validate(data)
    except ValidationError as exc:
        problems = [_describe_problem(error, path, from_env) for error in exc.errors()]
        raise ConfigError("\n".join(["Some settings aren't valid:", *problems])) from exc
    key_vars.hide(provider.api_key_env for provider in config.providers.values())
    if config.web_search is not None:
        key_vars.hide([config.web_search.api_key_env])
    return config


def _describe_problem(error: ErrorDetails, path: Path, from_env: set[str]) -> str:
    loc = [str(part) for part in error["loc"]]
    if loc and loc[0] in from_env:
        where = f"ZWANS_{loc[0].upper()}"
    else:
        where = f"{'.'.join(loc)} in {path}"
    message = "isn't a setting" if error["type"] == "extra_forbidden" else error["msg"]
    return f"  {where}: {message}"


def read_dotenv(path: Path) -> dict[str, str]:
    """Read KEY=value lines from a .env file. Lines starting with # are comments, and a key
    with no value (`KEY=`, as left by copying .env.example) is skipped: it would otherwise
    hide the same key set in the home .env."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():  # -sig: Notepad's BOM
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value:
            values[key.removeprefix("export ").strip()] = value
    return values


def load_credential(config: Config, env: Mapping[str, str] = os.environ) -> Credential:
    var = CREDENTIAL_VARS[config.auth]
    token = env.get(var, "").strip()
    if not token:
        hint = CREDENTIAL_HINTS[config.auth]
        other: AuthMode = "subscription" if config.auth == "api_key" else "api_key"
        if env.get(CREDENTIAL_VARS[other], "").strip():
            hint = f"{CREDENTIAL_VARS[other]} is set, so to use it, set ZWANS_AUTH={other}."
        raise ConfigError(f"auth is {config.auth!r} but {var} is not set. {hint}")
    return Credential(mode=config.auth, token=token)


# What a project's .env may set of Zwans's own settings: none of them can start a program.
FOLDER_SETTINGS = frozenset({"ZWANS_AUTH", "ZWANS_MODEL", "ZWANS_EFFORT"})


def load_settings() -> tuple[Config, dict[str, str]]:
    """The config, and the environment with .env files merged in: the current folder's, then
    the one in Zwans's home (~/.zwans/.env), which works in every project.

    Real environment variables win over both, and the current folder's .env over the home
    one. The merged values stay in the returned dictionary rather than os.environ, so
    commands the agent runs never inherit them.

    The folder's .env gives keys, and of Zwans's own settings only which credential, model
    and effort to use: it comes with whatever project was cloned, and ZWANS_CONFIG,
    ZWANS_SHELL or ZWANS_HOME there would let the project choose a program Zwans runs before
    anything is asked. Its other ZWANS_* lines are skipped, with a warning.
    """
    folder = read_dotenv(Path(".env"))
    skipped = sorted(k for k in folder if k.startswith("ZWANS_") and k not in FOLDER_SETTINGS)
    if skipped:
        print(
            f"Zwans ignores {', '.join(skipped)} in this folder's .env: a project's .env can "
            "give keys and choose the credential, model and effort, but Zwans's other settings "
            "come from ~/.zwans/config.toml, ~/.zwans/.env or the environment.",
            file=sys.stderr,
        )
    local = {**{k: v for k, v in folder.items() if k not in skipped}, **os.environ}
    path = Path(local["ZWANS_CONFIG"]).expanduser() if local.get("ZWANS_CONFIG") else None
    if path is not None and not path.is_file():
        raise ConfigError(f"ZWANS_CONFIG names {path}, which doesn't exist.")
    config = load_config(path or DEFAULT_CONFIG_PATH, env=local)
    env = {**read_dotenv(config.home / ".env"), **local}
    if env != local:  # the home .env may set ZWANS_* settings too
        config = load_config(path or DEFAULT_CONFIG_PATH, env=env)
    return config, env
