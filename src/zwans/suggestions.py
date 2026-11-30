"""What to do next, offered when a turn ends: a few short prompts the person can send with a
click in the web UI, or a key in the terminal.

They come from what happened in the turn, not from another model call, so they cost
nothing and arrive the moment the turn ends. Files were changed and nothing checked them:
run the tests. The tests failed: fix them. They passed: commit. The reply ended on a
question: say yes. The reply was cut off: keep going. A turn that only answered a question
offers nothing, rather than filler.
"""

import re
from typing import Any

from zwans.events import (
    Event,
    SubagentEvent,
    TextDelta,
    ToolCallRequested,
    ToolResult,
    TurnStarted,
    unwrap,
)

MAX = 3
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Rename"}
# Files whose change no test checks: notes and docs.
PROSE = (".md", ".mdx", ".txt", ".rst", ".adoc")
TEST_COMMAND = re.compile(
    r"\b(pytest|unittest|tox|nox|vitest|jest|mocha|go test|cargo test|npm (run )?test|"
    r"pnpm (run )?test|yarn test|bun test|mvn test|gradle test|rspec|phpunit|ctest|make test)\b"
)
COMMIT = re.compile(r"\bgit\s+(-C\s+\S+\s+)?commit\b")
EXIT = re.compile(r"\(exit code (-?\d+)\)\s*$")
OFFER = re.compile(
    r"\b(want me to|should i|shall i|would you like( me)? to|do you want( me)? to|"
    r"like me to|ready for me to)\b",
    re.IGNORECASE,
)


class Suggester:
    """Watches a turn's events and says what could come next once it ends."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._calls: dict[str, tuple[str, dict[str, Any]]] = {}
        self._reply = ""  # the model's text since its last tool call: what it ended on
        self._changed = False  # a file other than prose was changed
        self._tests: bool | None = None  # since the last change: passed, failed, or not run
        self._committed = False

    def observe(self, event: Event) -> None:
        if isinstance(event, SubagentEvent):
            # A subagent's changes and test runs count; its text isn't the reply.
            match unwrap(event):
                case ToolCallRequested(call_id=call_id, name=name, args=args):
                    self._calls[call_id] = (name, args)
                case ToolResult(call_id=call_id, content=content, is_error=is_error):
                    name, args = self._calls.get(call_id, ("", {}))
                    self._result(name, args, content, is_error)
            return
        match event:
            case TurnStarted():
                self._reset()
            case TextDelta(text=text):
                self._reply += text
            case ToolCallRequested(call_id=call_id, name=name, args=args):
                self._calls[call_id] = (name, args)
                self._reply = ""
            case ToolResult(call_id=call_id, content=content, is_error=is_error):
                name, args = self._calls.get(call_id, ("", {}))
                self._result(name, args, content, is_error)

    def _result(self, name: str, args: dict[str, Any], content: str, is_error: bool) -> None:
        if name in EDITS and not is_error:
            path = str(args.get("path", ""))
            if not path.lower().endswith(PROSE):
                self._changed, self._tests, self._committed = True, None, False
        elif name == "RunTests" and not is_error:
            self._tests = content.startswith("All tests passed")
        elif name == "Bash":
            command = str(args.get("command", ""))
            code = EXIT.search(content)
            passed = not is_error and code is not None and code.group(1) == "0"
            if COMMIT.search(command) and passed:
                self._committed = True
            elif TEST_COMMAND.search(command) and code is not None:
                self._tests = passed

    def suggest(self, stop_reason: str) -> list[str]:
        """Up to three prompts, the likeliest first; none when nothing obvious comes next."""
        found: list[str] = []
        if stop_reason in ("max_tokens", "max_steps", "pause_turn"):
            found.append("Keep going")
        elif stop_reason == "repeating":
            found.append("Try a different approach")
        elif stop_reason != "end_turn":
            return []
        reply = self._reply.strip()
        if reply.endswith("?") and OFFER.search(_last_sentence(reply)):
            found.append("Yes, go ahead")
        if self._tests is False:
            found.append("Fix the failing tests")
        elif self._changed and self._tests is None:
            found.append("Run the tests")
        if self._changed:
            if self._tests and not self._committed:
                found.append("Commit this")
            found.append("Review the changes for bugs")
        return found[:MAX]


def _last_sentence(text: str) -> str:
    """The question the reply ended on, without the paragraphs before it."""
    tail = text.rsplit("\n", 1)[-1]
    parts = re.split(r"(?<=[.!])\s+", tail)
    return parts[-1] if parts else tail
