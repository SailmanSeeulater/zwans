"""The environment variables that hold Zwans's own keys, and the environment without them.

That's what a command, a hook, an MCP server and the web page's terminal get
(executor/local.py's command_env), and Ship's git, which runs the project's hooks. So code
the agent wrote can't read or send out a key that was exported for Zwans. A variable the
config names as a key's (api_key_env) is one too. An MCP server that needs one is given it
by name, in the config's `env`.
"""

import os
from collections.abc import Iterable

_names = {
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    # The built-in providers' (providers/catalog.py)
    "DEEPINFRA_API_KEY",
    "DEEPSEEK_API_KEY",
    "FIREWORKS_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "TOGETHER_API_KEY",
    "VLLM_API_KEY",
    "XAI_API_KEY",
    "BRAVE_API_KEY",  # WebSearch's
}


def hide(names: Iterable[str | None]) -> None:
    """Keep these from what Zwans starts too, for as long as this process runs."""
    _names.update(name.upper() for name in names if name)


def is_key(name: str) -> bool:
    return name.upper() in _names  # Windows's names ignore case


def without_keys() -> dict[str, str]:
    """This process's environment, without Zwans's keys."""
    return {name: value for name, value in os.environ.items() if not is_key(name)}
