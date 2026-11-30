import asyncio
import re
import sys

import click
import pytest

from zwans.cli import render
from zwans.cli.render import CLEAR_LINE, Renderer, _block_end, heal
from zwans.events import (
    Event,
    HookReported,
    PermissionRequested,
    PermissionResolved,
    TextDelta,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
    TurnStarted,
)
from zwans.web import describe


def shown(capsys: pytest.CaptureFixture[str], *events: Event, markdown: bool = False) -> str:
    renderer = Renderer(markdown=markdown)
    for event in events:
        renderer.on_event(event)
    return capsys.readouterr().out


def call(call_id: str, name: str, **args: object) -> ToolCallRequested:
    return ToolCallRequested(call_id=call_id, name=name, args=args)


def test_a_grep_shows_its_pattern_and_where_it_looks(capsys: pytest.CaptureFixture[str]) -> None:
    out = shown(capsys, call("1", "Grep", pattern="before_turn", path="src"))

    assert out == "> Grep before_turn in src\n"


def test_call_lines_note_background_runs_extra_lines_and_offsets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = shown(
        capsys,
        call("1", "Bash", command="npm run dev", run_in_background=True),
        call("2", "Bash", command="python - <<'EOF'\nprint(1)\nEOF", timeout=600),
        call("3", "Read", path="pkg/stats.py", offset=200),
        call("4", "Read", path="a/" * 60 + "stats.py"),
    )

    lines = out.splitlines()
    assert lines[0] == "> Bash npm run dev (in the background)"
    assert lines[1] == "> Bash python - <<'EOF' (+2 lines) (timeout 600s)"
    assert lines[2] == "> Read pkg/stats.py (from line 200)"
    assert lines[3].startswith("> Read ...") and lines[3].endswith("a/stats.py")


def test_a_command_shows_the_end_of_its_output_and_its_exit_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    output = "\n".join(f"line {n}" for n in range(10))
    content = f"{output}\nFAILED test_x\n1 failed, 5 passed\n(exit code 0)"
    out = shown(
        capsys,
        call("1", "Bash", command="pytest -q | tail -5"),
        ToolResult(call_id="1", content=content),
    )

    assert out.splitlines()[1:] == [
        "  (9 earlier lines)",
        "  line 9",
        "  FAILED test_x",
        "  1 failed, 5 passed",
        "  (exit code 0)",
    ]


def test_a_command_with_no_output_shows_just_its_exit_code(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = shown(
        capsys,
        call("1", "Bash", command="false"),
        ToolResult(call_id="1", content="(no output)\n(exit code 1)"),
    )

    assert out.splitlines()[1:] == ["  (exit code 1)"]


def test_a_timed_out_command_says_why_it_stopped(capsys: pytest.CaptureFixture[str]) -> None:
    content = "starting server\nlistening\nStopped after 120s because it hadn't finished."
    out = shown(
        capsys,
        call("1", "Bash", command="npm start"),
        ToolResult(call_id="1", content=content, is_error=True),
    )

    assert out.splitlines()[1] == "  ! Stopped after 120s because it hadn't finished."


def test_results_of_calls_run_together_say_whose_they_are(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = shown(
        capsys,
        call("1", "Read", path="a.py"),
        call("2", "Read", path="b.py"),
        ToolResult(call_id="1", content="1\tx\n2\ty"),
        ToolResult(call_id="2", content="No such file: b.py", is_error=True),
        call("3", "Read", path="c.py"),
        ToolResult(call_id="3", content="1\tz\n2\tz\n3\tz"),
    )

    assert out.splitlines() == [
        "> Read a.py",
        "> Read b.py",
        "  Read a.py: (2 lines)",
        "  ! Read b.py: No such file: b.py",
        "> Read c.py",
        "  (3 lines)",
    ]


def test_web_results_say_what_was_found(capsys: pytest.CaptureFixture[str]) -> None:
    page = {
        "type": "web_fetch_result",
        "url": "https://pypi.org/project/httpx/",
        "content": {"title": "httpx", "source": {"type": "text", "data": "x" * 49_741}},
    }
    hits = [{"title": "httpx · PyPI", "url": "https://pypi.org"}, {"title": "httpx docs"}]
    out = shown(
        capsys,
        call("1", "web_fetch", url="https://pypi.org/project/httpx/"),
        ToolResult(call_id="1", content=describe(page)[0]),
        call("2", "web_search", query="httpx"),
        ToolResult(call_id="2", content=describe(hits)[0]),
    )

    lines = out.splitlines()
    assert lines[1] == "  httpx · https://pypi.org/project/httpx/ · 49,741 characters"
    assert lines[3] == "  2 results: httpx · PyPI, httpx docs"


def test_an_edit_shows_its_diff(capsys: pytest.CaptureFixture[str]) -> None:
    diff = "--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def sub(a, b):\n-    return a + b\n"
    diff += "+    return a - b\n"
    out = shown(
        capsys,
        call("1", "Edit", path="calc.py"),
        ToolResult(call_id="1", content="Replaced 1 occurrence in calc.py.", diff=diff),
    )

    assert out.splitlines() == [
        "> Edit calc.py",
        "  Replaced 1 occurrence in calc.py.",
        "    @@ -1,2 +1,2 @@",
        "     def sub(a, b):",
        "    -    return a + b",
        "    +    return a - b",
    ]


def test_an_approved_edit_doesnt_show_the_same_diff_twice(
    capsys: pytest.CaptureFixture[str],
) -> None:
    diff = "--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def sub(a, b):\n-    return a + b\n"
    diff += "+    return a - b\n"
    preview = diff.replace("@@ -1,2 +1,2 @@", "@@ -7,2 +7,2 @@")  # same change, own numbers
    other = diff.replace("a - b", "b - a")  # the file changed between question and edit

    out = shown(
        capsys,
        call("1", "Edit", path="calc.py"),
        PermissionRequested(call_id="1", reason="Edit calc.py changes files", preview=preview),
        ToolResult(call_id="1", content="Replaced 1 occurrence in calc.py.", diff=diff),
        call("2", "Edit", path="calc.py"),
        PermissionRequested(call_id="2", reason="Edit calc.py changes files", preview=preview),
        ToolResult(call_id="2", content="Replaced 1 occurrence in calc.py.", diff=other),
    )

    assert out.count("-    return a + b") == 1  # only the second, whose change differed
    assert "+    return b - a" in out


def test_a_long_diff_is_cut(capsys: pytest.CaptureFixture[str]) -> None:
    diff = "--- /dev/null\n+++ b/big.txt\n" + "".join(f"+{n}\n" for n in range(100))
    out = shown(capsys, ToolResult(call_id="1", content="Wrote big.txt.", diff=diff))

    assert out.splitlines()[-1] == "    ... 60 more lines"


def test_a_blocking_hook_is_reported_once(capsys: pytest.CaptureFixture[str]) -> None:
    message = "rm -rf is blocked by the project hook."
    out = shown(
        capsys,
        call("1", "Bash", command="rm -rf build"),
        HookReported(event="pre_tool", command="no_rm", message=message, call_id="1"),
        ToolResult(call_id="1", content=f"A pre_tool hook blocked this: {message}", is_error=True),
    )

    assert out.count(message) == 1


def test_markdown_is_rendered_a_block_at_a_time(capsys: pytest.CaptureFixture[str]) -> None:
    renderer = Renderer(markdown=True)

    for piece in ["## Do", "ne\n\nSome **bold** text.\n", "\n- one\n", "- two"]:
        renderer.on_event(TextDelta(text=piece))
    partial = capsys.readouterr().out
    renderer.on_event(TurnEnded(stop_reason="end_turn"))
    rest = capsys.readouterr().out

    assert partial.strip() == "Done"
    assert "Some bold text." in rest and "**" not in rest
    assert "• one" in rest and "• two" in rest


def screen(out: str) -> list[str]:
    """What a terminal shows after `out`: enough of one to follow the renderer's cursor moves
    (up, to the line's start, wiping to the end of the line or the screen); colours ignored."""
    rows, row, col = [""], 0, 0
    for piece in re.split(r"(\x1b\[[0-9;?]*[A-Za-z]|\r|\n)", out):
        if piece == "\n":
            row, col = row + 1, 0
            rows += [""] * (row + 1 - len(rows))
        elif piece == "\r":
            col = 0
        elif piece.startswith("\x1b["):
            if piece.endswith("A"):
                row = max(0, row - int(piece[2:-1] or 1))
            elif piece.endswith("J"):
                rows[row] = rows[row][:col]
                del rows[row + 1 :]
            elif piece.endswith("K"):
                rows[row] = rows[row][:col]
        elif piece:
            line = rows[row].ljust(col)
            rows[row] = line[:col] + piece + line[col + len(piece) :]
            col += len(piece)
    while rows and not rows[-1].strip():
        rows.pop()
    return [r.rstrip() for r in rows]


def test_in_a_terminal_the_block_being_written_shows_as_it_streams(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "## Plan\n\nFirst I'll read **the parser** and run `pytest -q`.\n\n- one\n- two\n\nDone."
    pieces = [TextDelta(text=text[i : i + 3]) for i in range(0, len(text), 3)]
    end = TurnEnded(stop_reason="end_turn")
    without = screen(shown(capsys, *pieces, end, markdown=True))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(render, "PREVIEW_EVERY", 0)

    renderer = Renderer(markdown=True)
    out, frames = "", []
    for piece in pieces:
        renderer.on_event(piece)
        out += capsys.readouterr().out
        frames.append(screen(out))
    renderer.on_event(end)
    out += capsys.readouterr().out

    assert screen(out) == without  # the drawing in place leaves nothing behind
    partial = [f for f in frames if f and f[-1].startswith("First I'll read the")]
    assert partial and partial[0][-1] != "First I'll read the parser and run pytest -q."
    assert not any("**" in line or "`" in line for frame in frames for line in frame)


def test_heal_closes_what_a_cut_off_paragraph_left_open() -> None:
    assert heal("This is **very imp") == "This is **very imp**"
    assert heal("Run `npm te") == "Run `npm te`"
    assert heal("Done.\n\n**") == "Done.\n\n"
    assert heal("All **done** and `ok`.") == "All **done** and `ok`."
    assert heal("```py\nx = '**'\n") == "```py\nx = '**'\n"


def test_a_markdown_block_ends_only_where_nothing_carries_it_on() -> None:
    assert _block_end("Para one.\n\nPara") == len("Para one.\n\n")
    assert _block_end("Para one.\n\nPa") is None  # too little of the next line to judge
    assert _block_end("Intro:\n\n1. first\n\n2. second") is None  # one list
    assert _block_end("```\ncode\n\nmore\n```\n\nAfter") == len("```\ncode\n\nmore\n```\n\n")
    assert _block_end("```\ncode\n\nmore") is None  # inside a fence


def test_the_status_line_shows_while_the_turn_runs(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    async def turn() -> Renderer:
        renderer = Renderer(spinner=True, markdown=False)
        renderer.on_event(TurnStarted(prompt="hi"))
        await asyncio.sleep(0.25)
        renderer.on_event(call("1", "Edit", path="a.py"))
        renderer.on_event(PermissionRequested(call_id="1", reason="Edit a.py changes files"))
        asking = click.unstyle(capsys.readouterr().out)
        await asyncio.sleep(0.25)
        assert capsys.readouterr().out == ""  # quiet while the user answers
        renderer.on_event(PermissionResolved(call_id="1", allowed=True))
        assert asking.endswith("> Edit a.py\n")
        await asyncio.sleep(0.15)
        renderer.on_event(ToolResult(call_id="1", content="Replaced 1 occurrence in a.py."))
        renderer.on_event(TextDelta(text="Done."))
        renderer.on_event(TurnEnded(stop_reason="end_turn"))
        await asyncio.sleep(0.15)
        return renderer

    renderer = asyncio.run(turn())
    out = click.unstyle(capsys.readouterr().out)

    assert renderer._status_task is None
    assert "Running Edit… 0s" in out
    assert out.endswith("\r  Replaced 1 occurrence in a.py.\nDone.\n")


def test_the_status_line_stays_off_without_a_terminal(capsys: pytest.CaptureFixture[str]) -> None:
    async def turn() -> None:
        renderer = Renderer(spinner=True)
        renderer.on_event(TurnStarted(prompt="hi"))
        await asyncio.sleep(0.15)
        renderer.on_event(TurnEnded(stop_reason="end_turn"))

    asyncio.run(turn())

    assert capsys.readouterr().out == ""


def test_an_interruption_wipes_the_echoed_ctrl_c(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    out = shown(capsys, TurnEnded(stop_reason="interrupted"))

    assert out.startswith(CLEAR_LINE)
    assert click.unstyle(out) == "\r[stopped: interrupted]\n"


def test_escape_codes_from_the_model_or_a_command_are_shown_as_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = shown(
        capsys,
        call("1", "Bash", command="cat notes.txt\x1b[2K\x1b[1Gls"),
        ToolResult(call_id="1", content="\x1b[31mred\x1b[0m\nhidden\x1b[8m\n(exit code 0)"),
        TextDelta(text="All done.\x1b[1A\x1b[2K"),
        TurnEnded(stop_reason="end_turn"),
        markdown=True,
    )

    assert "\x1b" not in out
    assert "> Bash cat notes.txt\\x1b[2K\\x1b[1Gls" in out
    assert "  red\n  hidden\n  (exit code 0)\n" in out  # colours dropped, so nothing is concealed
    assert "All done.\\x1b[1A\\x1b[2K" in out


def test_markdown_entities_cant_turn_into_bidi_overrides(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # printable() sees "&#x202E;" as plain text; markdown decodes it to U+202E afterwards.
    out = shown(
        capsys,
        TextDelta(text="Done &#x202E;fdp.exe&#x202C; and **bold**\n"),
        TurnEnded(stop_reason="end_turn"),
        markdown=True,
    )

    assert "\u202e" not in out and "\u202c" not in out
    assert "Done \\u202efdp.exe\\u202c and" in click.unstyle(out)
