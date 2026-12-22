"""Compaction: when the conversation gets too long, summarize its older part.

The summary replaces the older messages; the most recent ones stay word for word. Thinking
blocks are removed from the kept messages, because each was written with the full history
present and the API would reject (or drop) them once that history is gone.
"""

import json
from collections.abc import Callable, Sequence

from zwans.context.calls import TimedCall, context_split, counted_input
from zwans.context.tokens import approx_tokens
from zwans.events import ContextCompacted, Event
from zwans.messages import (
    ContentBlock,
    ImageBlock,
    Message,
    RawBlock,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from zwans.providers.base import ModelResponse, Provider, ProviderError
from zwans.web import web_calls, web_results

SUMMARY_SYSTEM = """\
You write handoff notes for a coding agent whose conversation got too long. Another agent \
will continue the work with only your notes and the most recent messages, so include \
everything it needs:
- what the user asked for, in their words where it matters
- decisions made, and why
- files read, created, or changed, with their paths and what changed
- commands run and what they showed, including errors and how they were fixed
- what is done, and what is left to do
Be specific: keep names, paths, numbers, and error messages. No preamble."""

SUMMARY_HEADER = "[Summary of the earlier conversation, written when it got too long]\n\n"
THINKING_TYPES = ("thinking", "redacted_thinking")
PREVIEW_CHARS = 2_000  # of each tool call and result, in what the summarizer reads


class Compactor:
    def __init__(
        self,
        provider: Provider,
        threshold: int,
        keep_messages: int = 8,
        summarizer: Provider | None = None,
    ) -> None:
        self.provider = provider  # the session's: its context window says when to compact
        self.summarizer = summarizer or provider  # writes the notes: compact_model, if set
        self.configured = threshold  # compact_at
        self.keep_messages = keep_messages
        self._counted_tokens = 0  # what the API counted for the last request, plus its reply
        self._counted_messages = 0  # how many messages that count covers
        # The system prompt and tool definitions, guessed by the session: they go with every
        # request, but nothing has counted them yet in a session just opened.
        self.overhead = 0
        # Told True as a summary starts being written and False once it's over, for a page
        # that shows it: it can take a minute, and nothing else says what the wait is for.
        self.on_work: Callable[[bool], None] | None = None
        # What goes back in word for word after the summary, which may drop or blur it: the
        # session's goal and what it has learned (session.py).
        self.standing: Callable[[], str] | None = None

    @property
    def threshold(self) -> int:
        """compact_at, or less for a model whose context the config says is smaller: compact
        at 80% of it, leaving room for the reply and the summary request."""
        window = getattr(self.provider, "context_window", None)
        if isinstance(window, int) and window > 0:
            return min(self.configured, window * 4 // 5)
        return self.configured

    def observe(self, response: ModelResponse, message_count: int) -> None:
        """Record the API's token count for the request that just finished."""
        self._counted_tokens = (
            response.input_tokens
            + response.cache_read_tokens
            + response.cache_write_tokens
            + response.output_tokens
        )
        self._counted_messages = message_count

    def estimate(self, messages: Sequence[Message]) -> int:
        """Tokens the next request will send: the API's last count plus a guess for what's new."""
        counted = self._counted_tokens if self._counted_messages else self.overhead
        return counted + approx_tokens(messages[self._counted_messages :])

    async def maybe_compact(self, messages: list[Message]) -> list[Event]:
        """Compact `messages` in place if they're over the threshold. Returns events to emit."""
        if self.estimate(messages) < self.threshold:
            return []
        return await self.compact(messages)

    async def compact(self, messages: list[Message]) -> list[Event]:
        """Compact `messages` in place now, whatever their size, as /compact asks. Returns
        events to emit: none when there's too little to summarize."""
        before = self.estimate(messages)
        cut = self._cut_point(messages)
        if cut is None:
            return []

        if self.on_work is not None:
            self.on_work(True)
        try:
            call, request = await self._summarize(messages[:cut])
        finally:
            if self.on_work is not None:
                self.on_work(False)
        response = call.response
        assert response is not None
        context = context_split(SUMMARY_SYSTEM, [], request, counted_input(response))
        usage: list[Event] = [response.usage_event(), call.event(context, "summary")]
        summary = "".join(b.text for b in response.content if isinstance(b, TextBlock)).strip()
        if not summary:
            return usage  # e.g. a refusal: carry on uncompacted
        removed = approx_tokens(messages)
        kept = [_without_thinking(message) for message in messages[cut:]]
        content: list[ContentBlock] = [TextBlock(text=SUMMARY_HEADER + summary)]
        standing = self.standing() if self.standing is not None else ""
        if standing:
            content.append(TextBlock(text=standing))
        summary_message = Message(role="user", content=content, turn=kept[0].turn)
        messages[:] = [summary_message, *kept]
        # Measured like `before`, which counts the system prompt and tools too: only the
        # messages changed.
        after = max(before - removed + approx_tokens(messages), approx_tokens(messages))
        # The best count until the next response recounts, so the estimate doesn't drop to
        # the messages alone.
        self._counted_tokens, self._counted_messages = after, len(messages)
        compacted = ContextCompacted(tokens_before=before, tokens_after=after, summary=summary)
        return [compacted, *usage]

    def can_compact(self, messages: Sequence[Message]) -> bool:
        """Whether there's enough to summarize: `compact` would call the model."""
        return self._cut_point(messages) is not None

    def _cut_point(self, messages: Sequence[Message]) -> int | None:
        """Where the kept part starts. It must be an assistant message, so no tool result is kept
        without the tool call it answers, and at least two messages must be summarized."""
        for index in range(len(messages) - self.keep_messages, 1, -1):
            if messages[index].role == "assistant":
                return index
        return None

    async def _summarize(self, older: Sequence[Message]) -> tuple[TimedCall, list[Message]]:
        prompt = "Write the handoff notes for this conversation:\n\n" + render_transcript(older)
        request = [Message(role="user", content=[TextBlock(text=prompt)])]
        call = TimedCall()
        async for _ in call.stream(self.summarizer, SUMMARY_SYSTEM, request, []):
            pass
        if call.response is None:
            raise ProviderError("The summary request ended without a response.")
        return call, request


def render_transcript(messages: Sequence[Message]) -> str:
    """The conversation as plain text, for the summarizer. Thinking blocks are left out."""
    lines: list[str] = []
    for message in messages:
        for block in message.content:
            if isinstance(block, TextBlock):
                lines.append(f"{message.role.upper()}: {block.text}")
            elif isinstance(block, ToolUseBlock):
                arguments = json.dumps(block.input, ensure_ascii=False)
                lines.append(f"TOOL CALL {block.name}: {_preview(arguments)}")
            elif isinstance(block, ToolResultBlock):
                label = "TOOL ERROR" if block.is_error else "TOOL RESULT"
                lines.append(f"{label}: {_preview(block.text())}")
            elif isinstance(block, ImageBlock):
                lines.append(f"{message.role.upper()}: [an image]")
            else:  # the web searches and fetches the API ran
                for call in web_calls([block]):
                    lines.append(f"TOOL CALL {call.name}: {json.dumps(call.args)}")
                for result in web_results([block]):
                    lines.append(f"TOOL RESULT: {result.content}")
    return "\n\n".join(lines)


def _preview(text: str) -> str:
    if len(text) <= PREVIEW_CHARS:
        return text
    return f"{text[:1_500]}\n[... {len(text) - 2_000:,} characters left out ...]\n{text[-500:]}"


def _without_thinking(message: Message) -> Message:
    content = [
        block
        for block in message.content
        if not (isinstance(block, RawBlock) and block.type in THINKING_TYPES)
    ]
    return message.model_copy(update={"content": content or [TextBlock(text="(thinking only)")]})
