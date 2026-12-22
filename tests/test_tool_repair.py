"""A local model's broken tool input is asked for again in the tool's schema, which the
server enforces, before the loop ever sees it."""

import json
from typing import Any

import httpx
import pytest
from helpers import user
from pydantic import ValidationError
from test_providers_openai import Server, delta, finish, sse, stream_all, usage

from zwans.messages import ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.providers.openai_compat import leaves_out
from zwans.tools.base import Tool, input_schema
from zwans.tools.multi_edit import MultiEditTool
from zwans.tools.write import WriteTool


def calls_write(arguments: str) -> bytes:
    call = {"index": 0, "id": "c1", "function": {"name": "Write", "arguments": arguments}}
    return sse(delta(tool_calls=[call]), finish("tool_calls"), usage(prompt=1000, completion=30))


def answer(content: str, prompt: int = 1100, completion: int = 20) -> httpx.Response:
    message = {"role": "assistant", "content": content}
    body: dict[str, Any] = {
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
    }
    return httpx.Response(200, json=body)


NO_SCHEMAS = httpx.Response(400, json={"error": {"message": "structured output is unavailable"}})


def test_input_that_isnt_json_is_repaired_in_the_tools_schema() -> None:
    server = Server(
        calls_write('{"path": "a.txt", "content": "hi'),  # cut off
        answer('{"path": "a.txt", "content": "hi"}'),
    )

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    assert isinstance(response, ModelResponse)
    assert response.content == [
        ToolUseBlock(id="c1", name="Write", input={"path": "a.txt", "content": "hi"})
    ]
    assert response.repairs == 1
    assert (response.input_tokens, response.output_tokens) == (2100, 50)  # both requests
    repair = server.bodies[1]
    assert repair["stream"] is False and "tools" not in repair
    schema = repair["response_format"]["json_schema"]
    assert schema["name"] == "Write" and "path" in schema["schema"]["properties"]
    assert "isn't a JSON object" in repair["messages"][-1]["content"]
    assert '"content": "hi' in repair["messages"][-2]["content"]  # what it sent, to fix


def test_input_that_doesnt_fit_the_tool_is_repaired_too() -> None:
    server = Server(
        calls_write('{"file": "a.txt", "content": "hi"}'),  # the wrong name for path
        answer('{"path": "a.txt", "content": "hi"}'),
    )

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    assert response.content[0].input == {"path": "a.txt", "content": "hi"}
    assert "path: Field required" in server.bodies[1]["messages"][-1]["content"]


def test_without_structured_output_a_misfit_reaches_the_tool_as_it_was() -> None:
    server = Server(calls_write('{"file": "a.txt", "content": "hi"}'), NO_SCHEMAS)

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    # The tool's own error tells the model what's wrong, as before.
    assert response.content[0].input == {"file": "a.txt", "content": "hi"}
    assert response.repairs == 0


def test_a_repair_that_still_doesnt_fit_changes_nothing() -> None:
    server = Server(calls_write('{"path": 3, "content": "hi"}'), answer('{"path": 3}'))

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    assert len(server.bodies) == 2
    assert response.content[0].input == {"path": 3, "content": "hi"} and response.repairs == 0


@pytest.mark.parametrize(
    "arguments",
    [
        '{"path": "a.txt"}',  # content isn't there under any name
        '{"file": "a.txt"}',  # one of the two is, at most
        '{"path": 3}',  # fixing the type would still leave content to make up
        # "{}" is asked for again whole: see test_providers_openai.py
    ],
)
def test_a_value_the_model_never_gave_isnt_asked_for(arguments: str) -> None:
    # The schema would force one, and the model would have to make it up.
    server = Server(calls_write(arguments), answer('{"path": "a.txt", "content": "made up"}'))

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    assert len(server.bodies) == 1
    assert response.content[0].input == json.loads(arguments) and response.repairs == 0


def test_a_cut_off_call_isnt_given_a_value_it_never_had() -> None:
    server = Server(calls_write('{"path": "a.txt"'), answer('{"path": "a.txt"}'))

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    schema = server.bodies[1]["response_format"]["json_schema"]["schema"]
    assert list(schema["properties"]) == ["path"] and schema["required"] == ["path"]
    # It's JSON now, and the tool's error will say that content is missing.
    assert response.content[0].input == {"path": "a.txt"} and response.repairs == 1


@pytest.mark.parametrize(
    "sent",
    [
        '{"file": "a.txt", "text": "hi',  # both may be there, misnamed
        "a.txt: hi",  # no telling what's in it
        '{path: "a.txt", content: "hi"}',
    ],
)
def test_a_broken_call_that_may_hold_every_value_is_asked_for_whole(sent: str) -> None:
    server = Server(calls_write(sent), answer('{"path": "a.txt", "content": "hi"}'))

    response = stream_all(server.provider(), [user("Make a.txt")])[-1]

    asked = server.bodies[1]["response_format"]["json_schema"]["schema"]
    assert asked == input_schema(WriteTool())
    assert response.content[0].input == {"path": "a.txt", "content": "hi"}


def misfit(tool: Tool[Any], given: dict[str, Any]) -> bool:
    try:
        tool.input_model.model_validate(given)
    except ValidationError as exc:
        return leaves_out(input_schema(tool), exc)
    raise AssertionError("it fits")


def test_what_counts_as_left_out_inside_a_list() -> None:
    tool = MultiEditTool()
    edit = {"path": "a.py", "old_string": "a", "new_string": "b"}
    assert misfit(tool, {"edits": [edit, {"path": "a.py", "old_string": "a"}]})
    assert not misfit(tool, {"edits": [{"path": "a.py", "old_string": "a", "new_str": "b"}]})
    # A stray field in one edit isn't where another edit's missing one went.
    assert misfit(tool, {"edits": [{**edit, "note": "x"}, {"path": "a.py", "old_string": "a"}]})
    assert not misfit(tool, {"edits": "a"})


def test_good_input_costs_no_extra_request() -> None:
    server = Server(calls_write('{"path": "a.txt", "content": "hi"}'))

    stream_all(server.provider(), [user("Make a.txt")])

    assert len(server.bodies) == 1
