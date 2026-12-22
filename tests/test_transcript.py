"""Joining a transcript's streamed text, as a session's page is sent it."""

from copy import deepcopy
from typing import Any

from zwans.transcript import joined


def piece(text: str, time: str = "t", kind: str = "text_delta") -> dict[str, Any]:
    return {"time": time, "type": kind, "text": text}


def test_runs_of_streamed_text_come_as_one_and_the_events_given_stay_as_they_were() -> None:
    call = {"time": "4", "type": "tool_call_requested", "name": "Read"}
    events = [
        piece("Hm", "0", "thinking_delta"),
        piece("m.", "1", "thinking_delta"),
        piece("Let ", "2"),
        piece("me look.", "3"),
        call,
        piece("Done", "5"),
        piece(".", "6"),
    ]
    before = deepcopy(events)

    assert joined(events) == [
        piece("Hmm.", "0", "thinking_delta"),
        piece("Let me look.", "2"),
        call,
        piece("Done.", "5"),
    ]
    assert events == before  # one may still be on its way to another client


def test_subagents_text_is_joined_only_with_their_own() -> None:
    def sub(task: str, text: str) -> dict[str, Any]:
        return {"type": "subagent", "task": task, "event": piece(text)}

    events = [sub("a", "1"), sub("a", "2"), sub("b", "3"), piece("4"), sub("b", "5")]
    before = deepcopy(events)

    assert joined(events) == [sub("a", "12"), sub("b", "3"), piece("4"), sub("b", "5")]
    assert events == before
    assert joined([]) == []
