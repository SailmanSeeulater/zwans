"""A side question (/btw): answered from the conversation as it stands, and not added to it.

The request is the session's own (its system prompt, its tools and its messages so far) with
the question at the end, so a provider that caches prompts reads nearly all of it from its
cache and the question costs little. The tools are there only for that: none runs. Some
models, small local ones above all, call a tool anyway, most of all when the user's last
words asked for one; then the question is asked once more with the conversation written out
as plain text and no tools offered (`plain`), which leaves the model nothing to call. A turn
that is running carries on meanwhile, neither stopped nor told.
"""

import json
from collections.abc import Sequence

from zwans.messages import ImageBlock, Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.providers.base import ModelResponse

RESULT_CHARS = 2_000  # of each tool result, in the plain-text retelling

NOTE = (
    "[A side question from the user, asked with /btw. Answer it now, briefly, from what is "
    "already in this conversation. Don't call any tool: none will run. This exchange isn't "
    "kept, so don't carry on with the task here or refer to this question later.]"
)


class AsideError(Exception):
    """A side question that can't be asked, or that got no answer. Says why, as a sentence."""


def request(messages: Sequence[Message], question: str) -> list[Message]:
    """The conversation so far with the question at its end, as a copy: the session's own
    messages are left alone, and a turn that is adding to them doesn't change this."""
    settled = [m.model_copy(update={"content": list(m.content)}) for m in messages]
    # While a turn's tools run, the last message is the model's call for them, and their
    # results aren't in yet. A request can't end there, so that one message is left out.
    if settled and settled[-1].role == "assistant" and _calls_tools(settled[-1]):
        settled.pop()
    asked = TextBlock(text=f"{NOTE}\n\n{question.strip()}")
    if settled and settled[-1].role == "user":
        # After the prompt or tool results the model hasn't answered yet: in that same
        # message, as words sent mid-turn are, so user and assistant still take turns.
        settled[-1].content.append(asked)
    else:
        settled.append(Message(role="user", content=[asked]))
    return settled


def plain(messages: Sequence[Message], question: str) -> list[Message]:
    """The conversation so far written out as text, with the question at its end: tool calls
    and their results become words, so the request carries no tool blocks and can be sent
    with no tools at all. A call still waiting for its result stays in, with none after it."""
    told: list[Message] = []
    for message in messages:
        text = "\n\n".join(part for part in map(_as_text, message.content) if part)
        if not text:
            continue
        if told and told[-1].role == message.role:
            # Two in a row once one between them said nothing: one message, as roles alternate.
            last = told[-1].content[0]
            assert isinstance(last, TextBlock)
            told[-1] = Message(
                role=message.role, content=[TextBlock(text=f"{last.text}\n\n{text}")]
            )
        else:
            told.append(Message(role=message.role, content=[TextBlock(text=text)]))
    return request(told, question)


def _as_text(block: object) -> str:
    if isinstance(block, TextBlock):
        return block.text
    if isinstance(block, ToolUseBlock):
        return f"[Called {block.name} with {json.dumps(block.input, ensure_ascii=False)}]"
    if isinstance(block, ToolResultBlock):
        parts = (
            [block.content]
            if isinstance(block.content, str)
            else [_as_text(b) for b in block.content]
        )
        body = "\n".join(p for p in parts if p)
        if len(body) > RESULT_CHARS:
            body = f"{body[:RESULT_CHARS]}\n[… {len(body) - RESULT_CHARS:,} more characters]"
        return f"[{'Error' if block.is_error else 'Result'}: {body}]"
    if isinstance(block, ImageBlock):
        return "[An image]"
    return ""  # thinking and provider blocks: nothing the answer needs


def tried_tools(response: ModelResponse | None) -> bool:
    """Whether a reply called a tool."""
    return response is not None and any(isinstance(b, ToolUseBlock) for b in response.content)


def answer_of(response: ModelResponse | None) -> str:
    """The text of a reply, for a provider that sent it whole and streamed none of it."""
    if response is None:
        return ""
    return "".join(block.text for block in response.content if isinstance(block, TextBlock))


def no_answer(response: ModelResponse | None) -> str:
    """Why a side question got no words back."""
    if response is None:
        return "The model's stream ended without a reply."
    called = [block.name for block in response.content if isinstance(block, ToolUseBlock)]
    if called:
        return (
            f"The model tried to use {called[0]} instead of answering. A side question gets "
            "no tools: ask it as an ordinary message if it needs them."
        )
    return "The model gave no answer."


def _calls_tools(message: Message) -> bool:
    return any(isinstance(block, ToolUseBlock) for block in message.content)
