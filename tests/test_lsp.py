import asyncio
import shutil
import sys
from collections.abc import Coroutine, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from helpers import collect, needs_bash, user

from zwans.config import Config, ConfigError, LspServerConfig, load_config
from zwans.events import PermissionRequested, ToolCallRequested, ToolResult
from zwans.executor.docker import parse_found
from zwans.executor.jail import JailExecutor, program_folder
from zwans.executor.local import LocalExecutor
from zwans.loop import SERVER_START, run_turn
from zwans.lsp import servers as servers_module
from zwans.lsp.client import PathMap, from_utf16, read_message, utf16_column
from zwans.lsp.edits import apply_edits
from zwans.lsp.servers import (
    BUILT_IN,
    LanguageServers,
    ServerSpec,
    changed_lines,
    describe,
    new_errors,
    server_specs,
    tsserver_beside,
)
from zwans.lsp.watch import SourceCache, changed, stamp
from zwans.messages import Message, TextBlock, ToolResultBlock, ToolUseBlock
from zwans.policy.engine import Approval, PermissionRequest, Permissions
from zwans.policy.rules import Decision, Mode, Policy, PolicyFile
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.tools.base import Tool, ToolContext, ToolError
from zwans.tools.bash import BashTool
from zwans.tools.edit import EditTool
from zwans.tools.lsp import LspInput, LspTool
from zwans.tools.refs import RenameInput, RenameTool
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


@pytest.mark.skipif(not shutil.which("pyright-langserver"), reason="pyright isn't installed")
def test_a_real_pyright_reports_a_type_error(tmp_path: Path, ctx: ToolContext) -> None:
    # The fake server answers whatever the client says it can do; pyright 1.1.390 went
    # silent when the client said it had workspace folders.
    (tmp_path / "app.py").write_text("x: int = 'no'\n", encoding="utf-8")
    pyright = next(spec for spec in BUILT_IN if spec.name == "pyright")
    servers = LanguageServers(tmp_path, [pyright])
    servers.approve(pyright)
    assert isinstance(ctx.executor, LocalExecutor)

    note = run(checked(servers, ctx.executor, "app.py", None))

    assert note.startswith("pyright now reports 1 error in app.py:\n  1:10 Type")
    assert "[reportAssignmentType]" in note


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


def shell_turn(
    ctx: ToolContext, servers: LanguageServers, *commands: str
) -> tuple[list[object], list[Message]]:
    calls = [
        ToolUseBlock(id=f"b{n}", name="Bash", input={"command": command})
        for n, command in enumerate(commands)
    ]
    provider = FakeProvider(
        [
            *(ModelResponse(content=[call], stop_reason="tool_use") for call in calls),
            ModelResponse(content=[TextBlock(text="Done.")], stop_reason="end_turn"),
        ]
    )
    messages = [user("change it")]
    assert isinstance(ctx.executor, LocalExecutor)
    perms = permissions(ctx.executor.root, "auto")

    async def go() -> list[object]:
        try:
            tools: list[Tool[Any]] = [BashTool(), WriteTool()]
            return list(
                await collect(
                    run_turn(provider, tools, messages, ctx, permissions=perms, servers=servers)
                )
            )
        finally:
            await servers.aclose()

    return run(go()), messages


def test_files_a_shell_command_changes_are_checked_like_an_edits(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "old.py").write_text("x = undefined_name\n", encoding="utf-8")  # not touched
    events, messages = shell_turn(
        ctx,
        servers,
        "printf 'y = undefined_name\\n' > new.py && printf 'z = 1\\n' > ok.py",
        "echo nothing changes",
    )

    first, second = results(messages)
    assert "(exit code 0)" in first
    assert "fake now reports 1 error in new.py:" in first
    assert "old.py" not in first and "ok.py" not in first  # unchanged, and clean
    assert "fake" not in second
    started = [e for e in events if isinstance(e, ToolCallRequested) and e.by == "zwans"]
    assert len(started) == 1


def test_only_so_many_of_a_shell_commands_files_are_checked(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    files = " ".join(f"m{n}.py" for n in range(10, 22))
    script = f"printf 'v = undefined_name\\n' | tee {files}"
    _, messages = shell_turn(ctx, servers, script)

    [said] = results(messages)
    assert said.count("now reports 1 error in") == 10
    assert "m10.py" in said and "m21.py" not in said  # in path order
    assert "(The command changed 2 more files that weren't checked.)" in said


def test_stamps_cover_source_files_outside_dependencies_and_dot_folders(tmp_path: Path) -> None:
    names = ("a.py", "pkg/b.PY", "notes.md", ".venv/c.py", "node_modules/d.py", "x/.hidden/e.py")
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("1\n", encoding="utf-8")

    before = stamp(tmp_path, {".py"})
    assert before is not None and sorted(before) == ["a.py", "pkg/b.PY"]
    assert stamp(tmp_path, {".py"}, limit=1) is None  # too many to watch

    (tmp_path / "a.py").write_text("2 + 2\n", encoding="utf-8")
    (tmp_path / "pkg" / "b.PY").unlink()
    (tmp_path / "new.py").write_text("3\n", encoding="utf-8")
    after = stamp(tmp_path, {".py"})
    assert after is not None and changed(before, after) == ["a.py", "new.py"]


def error_at(line: int, message: str = "bad") -> dict[str, Any]:
    start = {"line": line, "character": 0}
    return {"range": {"start": start, "end": start}, "message": message, "severity": 1, "code": "x"}


def test_an_error_is_the_same_one_if_its_line_moved_but_reads_the_same() -> None:
    old_text = "a = bad\nb = bad\n"
    new_text = "import os\na = bad\nb = bad\nc = bad\nb = bad\n"
    old = [error_at(0), error_at(1)]
    now = [error_at(1), error_at(2), error_at(3), error_at(4), error_at(2, "other")]

    fresh, kept = new_errors(now, new_text, old, old_text)

    # a and the first b were there before; c, the second b and the other message are new.
    assert [(e["range"]["start"]["line"], e["message"]) for e in fresh] == [
        (3, "bad"),
        (4, "bad"),
        (2, "other"),
    ]
    assert kept == 2


def test_the_source_cache_rereads_only_changed_files_and_gives_up_when_too_big(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.py").write_bytes(b"one\n")  # bytes: write_text adds \r on Windows
    (tmp_path / "b.py").write_bytes(b"two\n")
    cache = SourceCache(tmp_path)
    cache.refresh(stamp(tmp_path, {".py"}) or {})
    assert cache.text("a.py") == "one\n"

    (tmp_path / "a.py").write_bytes(b"one more\n")
    (tmp_path / "b.py").unlink()
    cache.refresh(stamp(tmp_path, {".py"}) or {})
    assert cache.text("a.py") == "one more\n" and cache.text("b.py") is None

    small = SourceCache(tmp_path, limit=5)
    small.refresh(stamp(tmp_path, {".py"}) or {})
    assert not small.enabled and small.text("a.py") is None


def test_errors_a_file_already_had_are_left_out_after_an_edit(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "app.py").write_text("x = undefined_name\ny = 1\nz = 2\n", encoding="utf-8")
    edits = [
        {"path": "app.py", "old_string": "z = 2", "new_string": "z = 3"},  # nothing new
        {"path": "app.py", "old_string": "y = 1", "new_string": "w = 0\ny = undefined_name"},
    ]
    calls = [ToolUseBlock(id=f"e{n}", name="Edit", input=args) for n, args in enumerate(edits)]
    provider = FakeProvider(
        [
            *(ModelResponse(content=[call], stop_reason="tool_use") for call in calls),
            ModelResponse(content=[TextBlock(text="Done.")], stop_reason="end_turn"),
        ]
    )
    allow = ["Edit(**)", f"Bash({servers.specs[0].command_text})"]

    _, messages = turn(provider, ctx, servers, permissions(tmp_path, "ask", allow=allow))

    quiet, loud = results(messages)
    assert "undefined_name" not in quiet  # the file's one error was there already
    assert "fake now reports 1 error in app.py:" in loud
    assert "3:5" in loud and "1:5" not in loud
    assert "Not shown: 1 error the file already had." in loud


def test_errors_a_file_already_had_are_left_out_after_a_shell_command(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "old.py").write_text("x = undefined_name\n", encoding="utf-8")
    _, messages = shell_turn(
        ctx,
        servers,
        "printf 'y = 1\\n' >> old.py",
        "printf 'z = undefined_name\\n' >> old.py",
    )

    quiet, loud = results(messages)
    assert "fake" not in quiet
    assert "fake now reports 1 error in old.py:" in loud and "3:5" in loud
    assert "Not shown: 1 error the file already had." in loud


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


# -- renaming by meaning

SHOP = """\
class Store:
    def total(self):
        return 1
"""
REPORT = """\
from shop import Store


def report(store: Store) -> int:
    return store.total() + Store().total()
"""


def rename_args(**overrides: object) -> dict[str, object]:
    args: dict[str, object] = {"old": "Store", "new": "Shop", "path": "shop.py", "line": 1}
    args.update(overrides)
    return args


def renamed(
    servers: LanguageServers, ctx: ToolContext, args: dict[str, object]
) -> tuple[RenameTool, str, str | None]:
    """A Rename by meaning, prepared and run as the loop does."""
    tool = RenameTool(servers.root, servers)

    async def go() -> tuple[str, str | None]:
        try:
            await tool.prepare(args, ctx)
            output = await tool.run(RenameInput.model_validate(args), ctx)
            return output.content, output.diff
        finally:
            await servers.aclose()

    content, diff = run(go())
    return tool, content, diff


def test_a_rename_by_meaning_edits_every_file_the_server_names(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SHOP, encoding="utf-8")
    (tmp_path / "report.py").write_text(REPORT, encoding="utf-8")
    (tmp_path / "notes.md").write_text("Store is a class.\n", encoding="utf-8")
    servers.approve(servers.specs[0])

    tool, content, diff = renamed(servers, ctx, rename_args())

    assert content == (
        "Renamed Store to Shop by meaning, through fake: 4 edits in 2 files: "
        "report.py (3), shop.py (1)."
    )
    assert (tmp_path / "shop.py").read_text(encoding="utf-8").startswith("class Shop:")
    report = (tmp_path / "report.py").read_text(encoding="utf-8")
    assert report.count("Shop") == 3 and "Store" not in report
    assert (tmp_path / "notes.md").read_text(encoding="utf-8") == "Store is a class.\n"
    assert diff is not None and "+++ b/report.py" in diff and "+++ b/shop.py" in diff
    # What the policy judged, and what the language check looks at after.
    assert sorted(tool.edited_paths(rename_args())) == ["report.py", "shop.py"]


def test_a_rename_that_moves_a_file_moves_it(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "main.py").write_text("import helpers\nhelpers.run()\n", encoding="utf-8")
    (tmp_path / "helpers.py").write_text("def run():\n    pass\n", encoding="utf-8")
    servers.approve(servers.specs[0])
    args = rename_args(old="helpers", new="tools", path="main.py", line=1)

    tool, content, diff = renamed(servers, ctx, args)

    assert content.endswith("main.py (2). Moved helpers.py to tools.py.")
    assert not (tmp_path / "helpers.py").exists()
    assert (tmp_path / "tools.py").read_text(encoding="utf-8") == "def run():\n    pass\n"
    assert (tmp_path / "main.py").read_text(encoding="utf-8") == "import tools\ntools.run()\n"
    assert diff is not None and "--- a/helpers.py\n+++ b/tools.py\n" in diff
    assert set(tool.edited_paths(args)) == {"main.py", "helpers.py", "tools.py"}


def test_a_rename_by_meaning_refuses_what_it_cant_make_safely(
    tmp_path: Path, ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "shop.py").write_text(SHOP, encoding="utf-8")
    (tmp_path / "report.py").write_text(REPORT, encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"

    def refused(env: dict[str, str], args: dict[str, object], problem: str) -> None:
        with monkeypatch.context() as patch:
            for name, value in env.items():
                patch.setenv(name, value)
            servers = LanguageServers(tmp_path, [fake_spec(tmp_path)])
            servers.approve(servers.specs[0])
            with pytest.raises(ToolError, match=problem):
                renamed(servers, ctx, args)
        assert (tmp_path / "shop.py").read_text(encoding="utf-8") == SHOP  # nothing written
        assert (tmp_path / "report.py").read_text(encoding="utf-8") == REPORT

    refused({"FAKE_LSP_NO_RENAME": "1"}, rename_args(), "fake can't rename. Leave out line")
    refused({"FAKE_LSP_STALE": "1"}, rename_args(), "for version 0 of it, but it has version 1")
    refused({"FAKE_LSP_OUTSIDE": str(outside)}, rename_args(), "outside the workspace")
    refused({}, rename_args(old="def", line=2), "says def on line 2 can't be renamed")
    refused({}, rename_args(old="Shelf"), "'Shelf' isn't on line 1")
    with pytest.raises(ToolError, match="No language server runs in this session"):
        run(RenameTool(tmp_path).prepare(rename_args(), ctx))


def test_a_file_changed_after_the_rename_was_worked_out_stops_it(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SHOP, encoding="utf-8")
    (tmp_path / "report.py").write_text(REPORT, encoding="utf-8")
    servers.approve(servers.specs[0])
    tool = RenameTool(tmp_path, servers)

    async def go() -> None:
        try:
            await tool.prepare(rename_args(), ctx)
            (tmp_path / "report.py").write_text(REPORT + "# later\n", encoding="utf-8")
            await tool.run(RenameInput.model_validate(rename_args()), ctx)
        finally:
            await servers.aclose()

    with pytest.raises(ToolError, match=r"report\.py changed after fake worked out the rename"):
        run(go())
    assert (tmp_path / "shop.py").read_text(encoding="utf-8") == SHOP


def rename_in_loop(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext, perms: Permissions
) -> list[Message]:
    messages = [user("rename it")]
    call = ToolUseBlock(id="r1", name="Rename", input=rename_args())
    provider = FakeProvider(
        [
            ModelResponse(content=[call], stop_reason="tool_use"),
            ModelResponse(content=[TextBlock(text="Done.")], stop_reason="end_turn"),
        ]
    )

    async def go() -> None:
        try:
            tools = [RenameTool(tmp_path, servers)]
            turn = run_turn(provider, tools, messages, ctx, permissions=perms, servers=servers)
            await collect(turn)
        finally:
            await servers.aclose()

    run(go())
    return messages


def test_in_the_loop_the_server_starts_then_each_file_of_the_rename_is_judged(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SHOP, encoding="utf-8")
    (tmp_path / "report.py").write_text(REPORT, encoding="utf-8")
    asked: list[PermissionRequest] = []

    async def approver(request: PermissionRequest) -> Approval:
        asked.append(request)
        return Approval.ONCE

    messages = rename_in_loop(tmp_path, servers, ctx, permissions(tmp_path, "ask", approver))

    assert [r.tool for r in asked] == ["LanguageServer", "Rename"]
    preview = asked[1].preview or ""
    assert "+++ b/report.py" in preview and "+++ b/shop.py" in preview  # the exact edits
    assert results(messages)[0].startswith("Renamed Store to Shop by meaning")
    assert "Shop" in (tmp_path / "report.py").read_text(encoding="utf-8")


def test_a_rename_touching_a_refused_file_changes_nothing(
    tmp_path: Path, servers: LanguageServers, ctx: ToolContext
) -> None:
    (tmp_path / "shop.py").write_text(SHOP, encoding="utf-8")
    (tmp_path / "report.py").write_text(REPORT, encoding="utf-8")
    command = f"Bash({servers.specs[0].command_text})"
    perms = permissions(tmp_path, "auto", allow=[command])
    perms.policy.add(PolicyFile(deny=["Edit(report.py)"]), "test")

    messages = rename_in_loop(tmp_path, servers, ctx, perms)

    (result,) = results(messages)
    assert "report.py" in result and "deny" in result
    assert (tmp_path / "shop.py").read_text(encoding="utf-8") == SHOP
    assert (tmp_path / "report.py").read_text(encoding="utf-8") == REPORT


def test_text_edits_count_utf16_and_refuse_overlaps() -> None:
    def edit(line: int, start: int, end: int, text: str) -> dict[str, object]:
        where = {
            "start": {"line": line, "character": start},
            "end": {"line": line, "character": end},
        }
        return {"range": where, "newText": text}

    text = "s = '😀' + old\nold()\n"
    column = utf16_column(text.split("\n")[0], text.index("old"))
    edits = [edit(1, 0, 3, "new"), edit(0, column, column + 3, "new"), edit(1, 0, 0, "# ")]
    assert apply_edits(text, edits) == "s = '😀' + new\n# new()\n"
    with pytest.raises(ValueError, match="overlap"):
        apply_edits(text, [edit(0, 0, 5, "x"), edit(0, 3, 6, "y")])
    assert apply_edits("a\n", [edit(9, 0, 0, "end")]) == "a\nend"  # past the end is the end


# -- servers in the sandboxes


class MappedExecutor(LocalExecutor):
    """Commands run here, but are told the workspace is somewhere else, as in a sandbox
    that mounts it at another path."""

    @property
    def command_root(self) -> Path:
        return Path("/sandbox/project")


def test_paths_are_mapped_between_here_and_the_sandbox(tmp_path: Path) -> None:
    paths = PathMap(tmp_path, Path("/sandbox/project"))
    assert paths.to_inside(tmp_path / "a" / "b.py") == PurePosixPath("/sandbox/project/a/b.py")
    assert paths.to_host(Path("/sandbox/project/a/b.py")) == tmp_path / "a" / "b.py"
    assert paths.to_inside(Path("/usr/lib/x.py")) == Path("/usr/lib/x.py")  # outside: as is
    assert paths.to_host(Path("/usr/lib/x.py")) == Path("/usr/lib/x.py")


def test_a_server_in_a_sandbox_is_told_its_paths_and_answered_in_ours(tmp_path: Path) -> None:
    (tmp_path / "shop.py").write_text(SOURCE, encoding="utf-8")
    servers = LanguageServers(tmp_path, [fake_spec(tmp_path)])
    executor = MappedExecutor(tmp_path, spill_dir=tmp_path.parent / "spill")
    servers.approve(servers.specs[0])
    tool = LspTool(servers)
    args = {"operation": "definition", "path": "shop.py", "line": 7, "symbol": "Store"}

    async def go() -> tuple[str, list[str]]:
        try:
            found = await tool.run(LspInput.model_validate(args), ToolContext(executor=executor))
            client = await servers.client(servers.specs[0], tmp_path / "shop.py", executor)
            return found.content, list(client.diagnostics)
        finally:
            await servers.aclose()

    definition, published = run(go())
    assert definition == "shop.py:1:7: class Store:"  # the server's path, made ours
    assert published == ["file:///sandbox/project/shop.py"]  # what the server was told


class ContainerExecutor(LocalExecutor):
    """Programs are found by asking, as in a Docker container, not on this machine."""

    programs_on_host = False

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.asked: list[list[str]] = []

    async def find_programs(self, names: Sequence[str]) -> dict[str, tuple[str, str]]:
        self.asked.append(list(names))
        python = Path(sys.executable).name
        return {python: (sys.executable, sys.executable)} if python in names else {}


def test_in_a_container_servers_are_looked_for_there(tmp_path: Path) -> None:
    (tmp_path / "shop.py").write_text(SOURCE, encoding="utf-8")
    missing = ServerSpec("missing", "Python", (".py",), ("no-such-language-server",))
    servers = LanguageServers(tmp_path, [missing, fake_spec(tmp_path)], on_host=False)
    executor = ContainerExecutor(tmp_path)

    assert servers.spec_for("shop.py") is None  # not looked for yet: none, not this machine's
    run(servers.locate(executor))

    assert executor.asked == [["no-such-language-server", Path(sys.executable).name]]
    assert servers.spec_for("shop.py") == servers.specs[1]
    servers.approve(servers.specs[1])
    assert run(checked(servers, executor, "shop.py", None)) == ""  # started, and answered


def test_the_container_says_where_its_programs_are() -> None:
    output = "pyright-langserver\t/usr/local/bin/pyright-langserver\t/usr/local/lib/x.js\njunk\n"
    assert parse_found(output, ["pyright-langserver", "gopls"]) == {
        "pyright-langserver": ("/usr/local/bin/pyright-langserver", "/usr/local/lib/x.js")
    }
    cli = "/usr/local/lib/node_modules/typescript-language-server/lib/cli.mjs"
    assert tsserver_beside(cli) == "/usr/local/lib/node_modules/typescript/lib/tsserver.js"


@pytest.mark.skipif(sys.platform == "win32", reason="the jail is Linux's; no POSIX paths here")
def test_the_jail_shows_a_server_from_outside_paths_and_gives_it_its_input(
    tmp_path: Path,
) -> None:
    tools = tmp_path / "tools"
    package = tools / "node_modules" / "pyright"
    package.mkdir(parents=True)
    (package / "langserver.js").write_text("", encoding="utf-8")
    link = tmp_path / "bin-elsewhere" / "pyright-langserver"
    link.parent.mkdir()
    link.symlink_to(package / "langserver.js")
    workspace = tmp_path / "work"
    workspace.mkdir()
    jail = JailExecutor(workspace, jail="/bin/true")

    jail.reveal(str(link))
    jail.reveal("/usr/bin/env")  # system folders are always there

    spec = jail.spec(["pyright-langserver", "--stdio"], stdin=True)
    assert str(tools.resolve()) in spec["read_only"]  # the folder holding its node_modules
    assert jail.revealed == [str(tools.resolve())]
    assert spec["stdin"] is True
    assert "stdin" not in jail.spec(["ls"])  # so an older jail still runs everything else
    assert program_folder(str(Path.home() / "x")) is None
