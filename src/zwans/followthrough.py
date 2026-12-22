"""Notices a reply that ends the turn with the work still to do.

A chat API ends the turn when a reply has no tool call. Small models often write "I will now
rename the function" or show the new code in the reply, and stop there: the turn is over and
nothing was changed. Or they get a call's input wrong, read that it didn't run, and write a
reply instead of calling again. Or they plan the next step in their thinking and send nothing
at all. Or a file they wrote doesn't parse, and they say it works. Or they say they've noted
something and saved nothing. This spots those endings, so the loop can send the model back once
or twice to do it (the `follow_through` setting). It reads the reply's text and which calls ran,
so it can be wrong; the note it sends says what to do if the task is in fact finished.
"""

import re
from collections.abc import Callable, Mapping, Sequence

from zwans.config import Config
from zwans.providers.base import Provider

# Saying what comes next: "I will now ...", "Let me ...", "Next, I'll ...".
INTENT = re.compile(
    r"\b(?:i\s+will|i'll|i\s+am\s+going\s+to|i'm\s+going\s+to|let\s+me|let's|let\s+us"
    r"|now,?\s+i|next,?\s+i|proceed(?:ing)?\s+(?:to|by|with))\b",
    re.IGNORECASE,
)
# The same words, said to the user rather than about the next step.
OFFER = re.compile(
    r"\blet\s+me\s+know\b|\bif\s+you\b|\bwould\s+you\s+like\b|\bwant\s+me\s+to\b|\bfeel\s+free\b",
    re.IGNORECASE,
)
CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
# A reply that stops on the tag that should open a call: "<tool_request>", "<tool_call>".
OPEN_TAG = re.compile(r"<(?:tool|function)[_ a-z]*>\s*\Z", re.IGNORECASE)
TAIL_SENTENCES = 2  # how much of the end of the reply counts as how it ended
MIN_CODE_LINES = 3  # a shorter block is an example or a command, not the change itself
LOCAL_FOLLOW_THROUGH = 2  # times a turn sends a local model back to finish what it announced

ANNOUNCED = (
    "You ended your turn after saying what you would do next, without doing it. Nobody has "
    "replied: you are still working on the same task. If it isn't finished, carry on now by "
    "calling the tool for that step. If it is finished, say so in one line."
)
ONLY_SHOWN = (
    "You showed code in your reply but changed no file this turn, so nothing has been done "
    "yet. If the task asks for a change, make it now with Edit or Write, then check it. If "
    "it only asked for an explanation, say you're done in one line."
)

ONLY_CLAIMED = (
    "You said you saved or noted that, but no tool that saves anything ran this turn, so nothing "
    "is kept. If you were asked to remember or save something, do it now with a tool (Memory "
    "keeps a note for later sessions; ToolSearch loads it). If not, say so in one line."
)
EMPTY = (
    "Your reply was empty: the user sees neither your thinking nor a result. You are still "
    "working on the same task. If it isn't finished, carry on now by calling the tool for the "
    "next step. If it is finished, say in a sentence or two what you did."
)
NEVER_RAN = (
    "Your last call, to {tools}, didn't run because its input was wrong, and you ended your turn "
    "without making it again. Nobody has replied: you are still working on the same task. If "
    "it isn't finished, call {tools} again now with all of its input. If it is finished, say "
    "so in one line."
)


def announces_a_step(text: str) -> bool:
    """Whether the reply ends by saying what the model is about to do."""
    if OPEN_TAG.search(text):
        return True
    without_code = CODE_BLOCK.sub(" ", text).strip()
    if not without_code or without_code.endswith("?"):
        return False  # a question hands the turn to the user, which is right
    sentences = [s for s in re.split(r"(?<=[.!:])\s+|\n+", without_code) if s.strip()]
    for sentence in sentences[-TAIL_SENTENCES:]:
        if INTENT.search(sentence) and not OFFER.search(sentence):
            return True
    return False


def only_shows_code(text: str) -> bool:
    """Whether the reply holds a block of code long enough to be the change itself."""
    return any(
        len(block.strip().splitlines()) >= MIN_CODE_LINES for block in CODE_BLOCK.findall(text)
    )


# "I've noted that", "I'll remember this", "Saved to memory.", but not "I noted two bugs".
CLAIM = re.compile(
    r"\b(?:I(?:'|\u2019)ve|I have|I(?:'|\u2019)ll|I will) (?:now |also |just )?"
    r"(?:noted (?:that|this|it|down|the fact)|remember(?:ed)? (?:that|this|it|to)|made a note"
    r"|keep (?:that|this|it) in mind|(?:saved|stored|recorded) (?:that|this|it|the note|a note))\b"
    r"|^(?:noted|saved|got it, noted)\b[.!:]"
    r"|\b(?:saved|added) (?:it |this |that )?to (?:my |your )?memory\b",
    re.I | re.M,
)


def only_claims(text: str) -> bool:
    """Whether the reply says something was saved or will be remembered."""
    return CLAIM.search(CODE_BLOCK.sub(" ", text)) is not None


def unfinished(text: str, changed: bool, never_ran: Sequence[str] = ()) -> str | None:
    """What to tell a model whose final reply left the work undone, or None when the reply
    reads as finished. `changed` is whether a tool that can change files ran this turn.
    `never_ran` names the tools of the last calls when none of those ran."""
    if never_ran and not text.rstrip().endswith("?"):
        return NEVER_RAN.format(tools=" and ".join(dict.fromkeys(never_ran)))
    if not text.strip():
        return EMPTY
    if only_claims(text):  # before the next: "I'll remember that" isn't a step to take
        return None if changed else ONLY_CLAIMED
    if announces_a_step(text):
        return ANNOUNCED
    if not changed and only_shows_code(text):
        return ONLY_SHOWN
    return None


def still_broken(broken: Mapping[str, str]) -> str | None:
    """What to tell a model that ends its turn with files it wrote not parsing."""
    if not broken:
        return None
    listed = "\n".join(f"- {path}: {problem}" for path, problem in broken.items())
    return (
        f"You ended your turn, but what you wrote doesn't work yet:\n{listed}\n"
        "Fix it now, then say in a sentence or two what you did. If it's meant to be like "
        "that, say so in one line."
    )


def follow_through_for(config: Config, provider: Provider) -> Callable[[], int]:
    """How many times a turn may send the model back to do what its final reply only
    announced: the `follow_through` setting, or, unset, LOCAL_FOLLOW_THROUGH for a model on
    a local server and 0 for any other. Asked each turn, as /model can switch between them."""

    def count() -> int:
        if config.follow_through is not None:
            return config.follow_through
        info = getattr(getattr(provider, "resolved", None), "info", None)
        return LOCAL_FOLLOW_THROUGH if info is not None and info.local else 0

    return count
