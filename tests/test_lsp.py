import asyncio
import shutil
import sys
from collections.abc import Coroutine, Sequence
from pathlib import Path
from typing import Any

import pytest
from helpers import collect, needs_bash, user

from zwans.config import Config, ConfigError, LspServerConfig, load_config
from zwans.events import PermissionRequested, ToolCallRequested, ToolResult
from zwans.executor.local import LocalExecutor
from zwans.loop import SERVER_START, run_turn
from zwans.lsp import servers as servers_module
from zwans.lsp.client import from_utf16, read_message, utf16_column
from zwans.lsp.servers import (
    BUILT_IN,
    LanguageServers,
    ServerSpec,
    changed_lines,
    describe,
    server_specs,
)
from zwans.messages import Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.policy.engine import Approval, PermissionRequest, Permissions
from zwans.policy.rules import Decision, Mode, Policy, PolicyFile
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.edit import EditTool
from zwans.tools.lsp import LspInput, LspTool
from zwans.tools.write import WriteTool

FAKE = Path(__file__).parent / "fake_lsp_server.py"

pytestmark = needs_bash


def fake_spec(root: Path) -> ServerSpec:
    # Inside the workspace, so the policy judges it as running a project file, not as a
    # command reaching outside.
    server = root / "server.py"
    shutil.copy(FAKE, server)
    return ServerSpec("fake", "Python", (".py",), (Path(sys.executable).name, str(server)))


@pytest.fixture
def servers(tmp_path: Path) -> LanguageServers:
    return LanguageServers(tmp_path, [fake_spec(tmp_path)])


def permissions(
    root: Path, mode: Mode, approver: object = None, allow: Sequence[str] = ()
) -> Permissions:
    policy = Policy.default()
    policy.add(PolicyFile(mode=mode, allow=list(allow)), "test")
    executor = LocalExecutor(root)
    return Permissions(
        policy,
        executor.contains,
        executor.relative,
        approver=approver,  # type: ignore[arg-type]
        root=executor.root,
    )


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


async def checked(
    servers: LanguageServers, executor: LocalExecutor, path: str, diff: str | None
) -> str:
    try:
        return await servers.check([path], diff, executor)
    finally:
        await servers.aclose()


def test_errors_after_an_edit_come_back_with_the_changed_lines_first(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "app.py").write_text(
        "x = undefined_name\n\n\ndef f():\n    return undefined_name  # WARN\n", encoding="utf-8"
    )
    diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -4,2 +4,2 @@\n def f():\n-    return 1\n"
        "+    return undefined_name  # WARN\n"
    )
    servers.approve(servers.specs[0])
    assert isinstance(ctx.executor, LocalExecutor)

    note = run(checked(servers, ctx.executor, "app.py", diff))

    assert note == (
        "fake now reports 2 errors in app.py:\n"
        "On lines this edit changed:\n"
        '  5:12 "undefined_name" is not defined [reportUndefinedVariable]\n'
        "Elsewhere in the file:\n"
        '  1:5 "undefined_name" is not defined [reportUndefinedVariable]'
    )  # the warning isn't an error, so it's left out


def test_a_clean_file_and_an_unapproved_server_say_nothing(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    assert isinstance(ctx.executor, LocalExecutor)
    assert run(checked(servers, ctx.executor, "ok.py", None)) == ""  # not approved: not started
    servers.approve(servers.specs[0])
    assert run(checked(servers, ctx.executor, "ok.py", None)) == ""
    assert run(checked(servers, ctx.executor, "notes.md", None)) == ""  # no server for it


def test_a_server_that_never_publishes_is_waited_for_only_so_long(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_LSP_SILENT", "1")
    monkeypatch.setattr(servers_module, "FIRST_WAIT", 0.3)
    (tmp_path / "app.py").write_text("x = undefined_name\n", encoding="utf-8")
    servers.approve(servers.specs[0])
    assert isinstance(ctx.executor, LocalExecutor)

    assert run(checked(servers, ctx.executor, "app.py", None)) == ""


def test_a_server_that_cant_start_is_remembered(tmp_path: Path, ctx: ToolContext) -> None:
    spec = ServerSpec("broken", "Python", (".py",), (Path(sys.executable).name, "-c", "pass"))
    servers = LanguageServers(tmp_path, [spec])
    servers.approve(spec)
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert isinstance(ctx.executor, LocalExecutor)

    assert run(checked(servers, ctx.executor, "app.py", None)) == ""
    assert "broken couldn't start" in servers.failed["broken"]
    assert servers.to_approve(["app.py"]) == []


def test_the_first_installed_server_for_a_file_is_used(tmp_path: Path) -> None:
    missing = ServerSpec("missing", "Python", (".py",), ("no-such-language-server",))
    present = ServerSpec("present", "Python", (".py", ".pyi"), (Path(sys.executable).name,))
    servers = LanguageServers(tmp_path, [missing, present])

    assert servers.spec_for("a/b.PY") == present
    assert servers.spec_for("README") is None
    assert servers.spec_for("x.rs") is None


def test_a_server_runs_from_the_nearest_project_folder(tmp_path: Path) -> None:
    spec = ServerSpec("go", "Go", (".go",), ("go",), roots=("go.mod",))
    (tmp_path / "svc" / "pkg").mkdir(parents=True)
    (tmp_path / "svc" / "go.mod").write_text("module svc\n", encoding="utf-8")
    servers = LanguageServers(tmp_path, [spec])

    assert servers.root_for(spec, tmp_path / "svc" / "pkg" / "a.go") == tmp_path / "svc"
    assert servers.root_for(spec, tmp_path / "main.go") == tmp_path


def test_changed_lines_from_a_diff() -> None:
    diff = (
        "--- a/a.py\n+++ b/a.py\n@@ -1,4 +1,4 @@\n one\n-two\n+TWO\n three\n four\n"
        "@@ -10,2 +10,1 @@\n ten\n-eleven\n"
        "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1,2 @@\n+a\n+b\n"
    )
    assert changed_lines(diff) == {"a.py": {2, 11}, "new.py": {1, 2}}


def test_columns_count_utf16_as_lsp_does() -> None:
    line = "s = '😀' + undefined_name"
    index = line.index("undefined_name")
    assert utf16_column(line, index) == index + 1  # the emoji is two UTF-16 units
    assert from_utf16(line, index + 1) == index
    error = {
        "range": {"start": {"line": 0, "character": index + 1}},
        "message": "bad\n  thing",
        "code": {"value": "E1"},
    }
    spec = ServerSpec("s", "Python", (".py",), ("s",))
    assert describe(spec, "a.py", [error], line, None) == (
        f"s now reports 1 error in a.py:\n  1:{index + 1} bad thing [E1]"
    )


def test_long_lists_of_errors_are_cut_short() -> None:
    errors = [{"range": {"start": {"line": n}}, "message": "e"} for n in range(15)]
    spec = ServerSpec("s", "Python", (".py",), ("s",))
    text = describe(spec, "a.py", errors, "\n" * 15, None)
    assert text.count("\n") == 11
    assert text.endswith("... and 5 more")


def test_stray_output_between_messages_is_skipped() -> None:
    async def go() -> list[object]:
        reader = asyncio.StreamReader()
        body = b'{"jsonrpc":"2.0","method":"x"}'
        reader.feed_data(
            b"some log line\r\n" + f"Content-Length: {len(body)}\r\n\r\n".encode() + body
        )
        reader.feed_eof()
        return [await read_message(reader), await read_message(reader)]

    assert run(go()) == [{"jsonrpc": "2.0", "method": "x"}, None]


# -- in the loop


def edit_turn(*paths_and_text: tuple[str, str]) -> FakeProvider:
    calls = [
        ToolUseBlock(id=f"w{n}", name="Write", input={"path": path, "content": text})
        for n, (path, text) in enumerate(paths_and_text)
    ]
    return FakeProvider(
        [
            *(ModelResponse(content=[call], stop_reason="tool_use") for call in calls),
            ModelResponse(content=[TextBlock(text="Done.")], stop_reason="end_turn"),
        ]
    )


def results(messages: list[Message]) -> list[str]:
    return [
        block.content if isinstance(block.content, str) else str(block.content)
        for message in messages
        for block in message.content
        if isinstance(block, ToolResultBlock)
    ]


def turn(
    provider: FakeProvider, ctx: ToolContext, servers: LanguageServers, perms: Permissions | None
) -> tuple[list[object], list[Message]]:
    messages = [user("write it")]

    async def go() -> list[object]:
        try:
            return list(
                await collect(
                    run_turn(
                        provider,
                        [WriteTool(), EditTool()],
                        messages,
                        ctx,
                        permissions=perms,
                        servers=servers,
                    )
                )
            )
        finally:
            await servers.aclose()

    return run(go()), messages


def test_the_server_starts_once_and_each_edit_hears_what_it_reports(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    provider = edit_turn(("a.py", "x = undefined_name\n"), ("b.py", "y = 2\n"))
    allow = ["Write(**)", f"Bash({servers.specs[0].command_text})"]

    events, messages = turn(provider, ctx, servers, permissions(tmp_path, "ask", allow=allow))

    started = [e for e in events if isinstance(e, ToolCallRequested) and e.by == "zwans"]
    assert [(e.name, e.args["language"]) for e in started] == [("LanguageServer", "Python")]
    said = [e for e in events if isinstance(e, ToolResult) and e.call_id == started[0].call_id]
    assert said[0].content == "Started fake for Python files." and not said[0].is_error
    first, second = results(messages)
    assert first.startswith("Created a.py") or "a.py" in first
    assert "fake now reports 1 error in a.py:" in first
    assert '1:5 "undefined_name" is not defined' in first
    assert "fake" not in second  # b.py is clean


def test_in_ask_mode_the_person_is_asked_once_and_a_no_sticks(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    asked: list[PermissionRequest] = []

    async def approver(request: PermissionRequest) -> Approval:
        asked.append(request)
        return Approval.NO if request.tool == "LanguageServer" else Approval.ONCE

    provider = edit_turn(("a.py", "x = undefined_name\n"), ("b.py", "y = undefined_name\n"))
    events, messages = turn(provider, ctx, servers, permissions(tmp_path, "ask", approver))

    assert [r.tool for r in asked] == ["Write", "LanguageServer", "Write"]
    assert asked[1].args["command"] == servers.specs[0].command_text
    assert sum(isinstance(e, PermissionRequested) for e in events) == 3
    assert all("undefined_name" not in text for text in results(messages))


def test_with_nobody_to_ask_the_server_isnt_started_or_shown(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    provider = edit_turn(("a.py", "x = undefined_name\n"))
    perms = permissions(tmp_path, "ask", allow=["Write(**)"])

    events, messages = turn(provider, ctx, servers, perms)

    assert not any(isinstance(e, ToolCallRequested) and e.by == "zwans" for e in events)
    assert "undefined_name" not in results(messages)[0]


def test_language_servers_are_judged_as_programs_that_run_code(tmp_path: Path) -> None:
    args = {"command": "pyright-langserver --stdio", "language": "Python"}
    assert permissions(tmp_path, "auto").check(SERVER_START, args).decision == Decision.ALLOW
    assert permissions(tmp_path, "ask").check(SERVER_START, args).decision == Decision.ASK
    assert permissions(tmp_path, "read-only").check(SERVER_START, args).decision == Decision.DENY
    gopls = {"command": "env GOTOOLCHAIN=local GOPROXY=off gopls", "language": "Go"}
    assert permissions(tmp_path, "auto").check(SERVER_START, gopls).decision == Decision.ALLOW


# -- the Lsp tool

SOURCE = """\
class Store:
    def total(self):
        return 1


def report(store):
    return store.total() + Store().total()
"""


def test_the_lsp_tool_answers_questions_about_the_code(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SOURCE, encoding="utf-8")
    tool = LspTool(servers)
    assert tool.commands({"path": "shop.py"}) == [servers.specs[0].command_text]

    async def go() -> list[str]:
        try:
            return [
                (await tool.run(LspInput.model_validate(args), ctx)).content
                for args in (
                    {"operation": "definition", "path": "shop.py", "line": 7, "symbol": "Store"},
                    {"operation": "references", "path": "shop.py", "line": 2, "symbol": "total"},
                    {"operation": "hover", "path": "shop.py", "line": 6, "symbol": "report"},
                    {"operation": "symbols", "path": "shop.py"},
                    {"operation": "workspace_symbols", "path": "shop.py", "query": "rep"},
                    {"operation": "diagnostics", "path": "shop.py"},
                )
            ]
        finally:
            await servers.aclose()

    definition, references, hover, symbols, found, diagnostics = run(go())
    assert definition == "shop.py:1:7: class Store:"
    assert references.splitlines() == [
        "shop.py:2:9: def total(self):",
        "shop.py:7:18: return store.total() + Store().total()",
        "shop.py:7:36: return store.total() + Store().total()",
    ]
    assert hover == "report: a toy hover"
    assert symbols.splitlines() == ["1: class Store", "  2: method total", "6: function report"]
    assert found == "function report  shop.py:6:1"
    assert diagnostics == "fake reports no errors in shop.py."
    assert tool.commands({"path": "shop.py"}) == []  # started: nothing more to judge


def test_the_lsp_tool_explains_what_it_cant_do(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SOURCE, encoding="utf-8")
    (tmp_path / "main.rs").write_text("fn main() {}\n", encoding="utf-8")
    tool = LspTool(servers)

    async def go() -> None:
        try:
            for args, problem in (
                (
                    {"operation": "definition", "path": "shop.py", "line": 1, "symbol": "nope"},
                    "'nope' isn't on line 1",
                ),
                ({"operation": "symbols", "path": "main.rs"}, "rustup component add rust-analyzer"),
                ({"operation": "symbols", "path": "notes.md"}, "no language server for .md"),
                ({"operation": "workspace_symbols", "path": "shop.py"}, "needs a query"),
                ({"operation": "hover", "path": "shop.py"}, "Give line"),
            ):
                with pytest.raises(ToolError, match=problem):
                    await tool.run(LspInput.model_validate(args), ctx)
        finally:
            await servers.aclose()

    run(go())


# -- configuration


def test_configured_servers_come_first_and_can_change_built_in_ones(tmp_path: Path) -> None:
    specs = server_specs(
        {
            "mine": LspServerConfig(command=["my-ls"], extensions=["py"]),
            "pyright": LspServerConfig(command=["pyright-langserver", "--stdio", "--verbose"]),
            "clangd": LspServerConfig(disabled=True),
        }
    )
    names = [spec.name for spec in specs]
    assert names[0] == "mine" and specs[0].extensions == (".py",)
    assert "clangd" not in names
    pyright = specs[names.index("pyright")]
    assert pyright.command[-1] == "--verbose" and pyright.extensions == (".py", ".pyi")
    assert len(specs) == len(BUILT_IN) + 1 - 1


def test_a_server_of_the_configs_own_needs_a_command_and_extensions(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('[lsp_servers.mine]\ncommand = ["my-ls"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="needs command and extensions"):
        load_config(config, {})
    assert Config().lsp is True
