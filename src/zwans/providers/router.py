"""The session's provider: sends each request to wherever the current model runs, so /model
can switch between Claude and any OpenAI-compatible server mid-session."""

from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from zwans.config import Config, load_credential
from zwans.messages import Message
from zwans.providers.base import ModelResponse, Provider, StreamItem
from zwans.providers.catalog import ANTHROPIC, Resolved, register_prices, resolve
from zwans.providers.openai_compat import OpenAICompatProvider
from zwans.tools.base import Tool

if TYPE_CHECKING:
    from zwans.providers.anthropic import AnthropicProvider

type Backend = AnthropicProvider | OpenAICompatProvider


class ModelRouter:
    def __init__(
        self,
        config: Config,
        env: Mapping[str, str],
        model: str,
        make_backend: Callable[[Resolved], Backend] | None = None,
    ) -> None:
        """Raises ModelError (a ConfigError) when `model` can't be used."""
        self.config = config
        self.env = env
        self._given_backend = make_backend
        self._make_backend = make_backend or self._backend_for
        self._backends: dict[str, Backend] = {}  # by provider, made when first needed
        self._helpers: dict[str, ModelRouter] = {}  # other models' routers, by model name
        register_prices(config)
        self.set_model(model)

    def set_model(self, model: str) -> None:
        """Switch to `model`. Raises ModelError, keeping the current model, when it can't be
        used."""
        resolved = resolve(model, self.config, self.env)
        backend = self._backends.get(resolved.provider)
        if backend is None:
            backend = self._make_backend(resolved)
            self._backends[resolved.provider] = backend
        backend.set_model(resolved.model_id)
        self.resolved = resolved
        self.current = backend
        self.model = resolved.name

    @property
    def context_window(self) -> int | None:
        """The current model's context, when the config gives it, so compaction comes first."""
        return self.resolved.context_window

    @property
    def last_request(self) -> dict[str, Any] | None:
        return self.current.last_request

    @property
    def local(self) -> bool:
        """Whether the current model runs on this machine."""
        return self.resolved.info is not None and self.resolved.info.local

    def stream(
        self, system: str, messages: Sequence[Message], tools: Sequence[Tool[Any]]
    ) -> AsyncIterator[StreamItem]:
        return self.current.stream(system, messages, self._offered(tools))

    def warm(self, system: str, messages: Sequence[Message], tools: Sequence[Tool[Any]]) -> None:
        """Get a model on this machine ready for the next message (OpenAICompatProvider.warm).
        Nothing for a hosted one, which charges for what it reads and is quick at it."""
        if self.local and isinstance(self.current, OpenAICompatProvider):
            self.current.warm(system, messages, self._offered(tools))

    def answers_briefly(self) -> bool:
        """Whether `brief` can be asked: only of a model on this machine. A hosted one is quick,
        and its server may not know the setting."""
        return self.local and isinstance(self.current, OpenAICompatProvider)

    async def brief(
        self, system: str, messages: Sequence[Message], most: int
    ) -> ModelResponse | None:
        """A few words from a model on this machine, without thinking first
        (OpenAICompatProvider.brief)."""
        if isinstance(self.current, OpenAICompatProvider):
            return await self.current.brief(system, messages, most)
        return None

    async def embed(self, model: str, texts: list[str]) -> list[list[float]] | None:
        """What an embedding model on this machine makes of `texts` (OpenAICompatProvider.embed).
        None for a hosted model's server: the texts are the user's, and stay here."""
        if self.local and isinstance(self.current, OpenAICompatProvider):
            return await self.current.embed(model, texts)
        return None

    def _offered(self, tools: Sequence[Tool[Any]]) -> Sequence[Tool[Any]]:
        """The tools the current model is told about. Claude's web tools run on Anthropic's
        servers, so with those on, Zwans's own stand-ins (WebFetch, WebSearch) are left out:
        the model would otherwise have two ways to do one thing."""
        if self.resolved.provider == ANTHROPIC and self.config.web:
            return [tool for tool in tools if not getattr(tool, "local_web", False)]
        return tools

    def helper(self, model: str | None) -> "ModelRouter":
        """A router fixed on `model`, for work the session hands to another model (subagents,
        compaction): itself when `model` is unset. Its own backends, so /model switching this
        router leaves it alone. Raises ModelError when `model` can't be used."""
        if not model:
            return self
        name = resolve(model, self.config, self.env).name
        if name not in self._helpers:
            self._helpers[name] = ModelRouter(self.config, self.env, model, self._make_backend)
        return self._helpers[name]

    def plain(self, model: str) -> "ModelRouter":
        """A router fixed on `model` whose requests offer no web search: for a small question
        beside the conversation that must reach nothing but the model. Raises ModelError when
        `model` can't be used."""
        name = resolve(model, self.config, self.env).name
        key = f"plain {name}"
        if key not in self._helpers:
            config = self.config.model_copy(update={"web": False})
            self._helpers[key] = ModelRouter(config, self.env, name, self._given_backend)
        return self._helpers[key]

    async def aclose(self) -> None:
        for backend in self._backends.values():
            await backend.aclose()
        for helper in self._helpers.values():
            await helper.aclose()

    def _backend_for(self, resolved: Resolved) -> Backend:
        config = self.config
        if resolved.provider == ANTHROPIC:
            # Anthropic's library is thousands of modules and over half of Zwans's start-up, so
            # it's loaded only for a session that uses Claude.
            from zwans.providers.anthropic import AnthropicProvider

            return AnthropicProvider(
                load_credential(config, self.env),
                resolved.model_id,
                config.effort,
                config.max_tokens,
                config.prompt_cache,
                config.web,
            )
        assert resolved.info is not None
        return OpenAICompatProvider(
            resolved.info.endpoint(self.env), resolved.model_id, config.effort
        )


def helper(provider: Provider, model: str | None) -> Provider:
    """The provider for work handed to `model`: a router of its own when `provider` routes,
    and `provider` itself otherwise (a scripted model in tests, where there's only one)."""
    return provider.helper(model) if isinstance(provider, ModelRouter) else provider
