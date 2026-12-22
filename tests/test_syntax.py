"""Telling a model that a file it wrote doesn't parse."""

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest
from helpers import collect, user

from zwans import syntax
from zwans.events import HookReported, ToolResult
from zwans.executor.local import LocalExecutor
from zwans.loop import run_turn
from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.tools.base import ToolContext
from zwans.tools.write import WriteTool

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node isn't installed")
PAGE = '<!doctype html>\n<button id="add">Add</button>\n<script>\n{}\n</script>\n'


def problem(path: str, text: str) -> str:
    return asyncio.run(syntax.problem(path, text))


def test_python_json_and_toml_are_read() -> None:
    assert problem("a.py", "def f(:\n  pass").startswith("line 1: ")
    assert problem("a.json", '{"a": 1,\n}').startswith("line ")
    assert problem("a.toml", "a = ") != ""
    assert problem("a.py", "x = 1") == problem("a.json", "[1]") == problem("a.toml", "a = 1") == ""
    # Those with comments in them, and kinds nothing here reads.
    assert problem("tsconfig.json", "{ // strict\n}") == problem("a.rs", "fn (") == ""


@needs_node
def test_a_script_that_doesnt_parse_is_placed_on_the_pages_own_line() -> None:
    found = problem("a.html", PAGE.format("const a = 1;\nconst b = <li>;"))

    assert "none of it runs: line 5: Unexpected token '<'" in found
    assert problem("a.js", "const = 1").startswith("line 1: ")
    assert problem("a.js", "export const A = () => <b>hi</b>;") == ""
    assert problem("a.js", "with (Math) max(1, 2);") == problem("a.js", "await 1;") == ""
    assert problem("a.js", 'import x from "./x.js";\nexport default x;') == ""


@needs_node
def test_a_page_whose_script_looks_for_what_isnt_there() -> None:
    absent = PAGE.format('document.getElementById("ad").onclick = go;')
    made = PAGE.format('list.innerHTML = `<b id="n"></b>`; document.getElementById("n");')
    present = PAGE.format("document.getElementById('add').onclick = () => {};")

    assert "looks up `#ad`, which isn't on the page" in problem("a.html", absent)
    assert problem("a.html", made) == problem("a.html", present) == ""
    css = PAGE.format('const go = document.querySelector(".go"); go.focus();')
    asks_first = PAGE.format(
        'if (document.querySelector(".go")) alert(); document.querySelector("#go")?.focus();'
    )
    assert "looks up `.go`, which" in problem("a.html", css)
    assert problem("a.html", asks_first) == ""
    inside = 'document.querySelector("body {}").focus();'
    assert "`body form`" in problem("a.html", PAGE.format(inside.format("form")))
    assert problem("a.html", PAGE.format(inside.format("button#add"))) == ""
    assert problem("a.html", PAGE.format("x.innerHTML = '<form>';" + inside.format("form"))) == ""


@needs_node
def test_lookups_through_a_pages_own_shortcut() -> None:
    by_id = "const $ = (id) => document.getElementById(id);\n"
    select = "const $ = s => document.querySelector(s);\n"

    # What looks up by id was given a selector.
    assert "getElementById `body #add`" in problem(
        "a.html", PAGE.format(by_id + '$("body #add").focus();')
    )
    assert "`#total`" in problem("a.html", PAGE.format(by_id + '$("total").hidden = true;'))
    assert "`.row`" in problem("a.html", PAGE.format(select + "$('.row').remove();"))
    fine = by_id + '$("add").focus(); if ($("total")) alert(); $("total")?.remove();'
    assert problem("a.html", PAGE.format(fine)) == ""


def test_a_call_to_a_function_nothing_defines() -> None:
    def script(code: str, before: str = "") -> str:
        return problem("a.html", before + PAGE.format(code))

    assert "calls load(), which isn't defined" in script("load();\nfunction save() {}\nsave();")
    assert "calls addBook(), which" in script("let a;", '<button onclick="addBook()">Add</button>')
    for fine in (
        "function go(done) { done(); } go(() => {});",
        "const { a, b: c } = window; a(); c(); class T { run() { this.run(); } }",
        "x = `width: calc(1px) ${open ? `a (${fmt(1)})` : 'b (c)'}`; function fmt(n) { return n; }",
        "// see this (that)\nx = 'call(me)'; y = /foo(bar)/.test(x); requestAnimationFrame(alert);",
    ):
        assert script(fine) == "", fine


def test_a_link_to_a_place_that_isnt_on_the_page() -> None:
    page = '<a href="#prices">Prices</a> <a href="#top">Up</a> <a href="#/route">App</a>'

    assert "It links to #prices, but nothing" in problem("a.html", page)
    assert problem("a.html", page + "{% include 'prices.html' %}") == ""
    assert problem("a.html", page + '<script src="app.js"></script>') == ""
    assert problem("a.html", page + '<h2 id="prices">Prices</h2>') == ""


@needs_node
def test_templates_data_and_other_files_scripts_are_left_alone() -> None:
    assert problem("a.html", PAGE.format("const user = {{ user|tojson }};")) == ""
    assert problem("a.html", '<script type="application/json">{"a": </script>') == ""
    assert problem("a.html", '<script src="a.js"></script><p>const = </p>') == ""


def test_a_page_cut_off_in_its_script_is_said_to_be() -> None:
    assert "never closed" in problem("a.html", "<h1>Hi</h1><script>const a = 1;")


def says(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn")


def writes(content: str) -> ModelResponse:
    block = ToolUseBlock(
        id=f"c{len(content)}", name="Write", input={"path": "a.py", "content": content}
    )
    return ModelResponse(content=[block], stop_reason="tool_use")


def test_a_turn_doesnt_end_on_a_file_that_doesnt_parse(tmp_path: Path) -> None:
    provider = FakeProvider([writes("def f(:"), says("Done!"), writes("x = 1"), says("Fixed.")])
    ctx = ToolContext(executor=LocalExecutor(tmp_path))

    events: list[Any] = asyncio.run(
        collect(run_turn(provider, [WriteTool()], [user("Write it")], ctx, follow_through=2))
    )

    first, second = [e.content for e in events if isinstance(e, ToolResult)]
    assert "a.py doesn't work as it is. line 1" in first and second == "Wrote a.py."
    [sent_back] = [e.message for e in events if isinstance(e, HookReported)]
    assert "a.py: line 1" in sent_back


def test_a_file_that_didnt_parse_before_isnt_blamed_on_the_edit(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text('print "Python 2"\n')
    provider = FakeProvider([writes('print "Still 2"\n'), says("Done.")])
    ctx = ToolContext(executor=LocalExecutor(tmp_path))

    events: list[Any] = asyncio.run(
        collect(run_turn(provider, [WriteTool()], [user("Edit it")], ctx, follow_through=2))
    )

    assert [e.content for e in events if isinstance(e, ToolResult)] == ["Wrote a.py."]
    assert not [e for e in events if isinstance(e, HookReported)]
