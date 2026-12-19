"""A side question (/btw): answered from the conversation as it stands, and not added to it.

The request is the session's own (its system prompt, its tools and its messages so far) with
the question at the end, so a provider that caches prompts reads nearly all of it from its
cache and the question costs little. The tools are there only for that: none runs, and a
reply that calls one instead of answering is reported as no answer. A turn that is running
carries on meanwhile, neither stopped nor told.
"""

from collections.abc import Sequence

from zwans.messages import Message, TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse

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
