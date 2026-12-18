import sys
from pathlib import Path

import pytest

from zwans.cli.mcp_check import check_servers
from zwans.config import Config, McpServerConfig

FAKE_SERVER = Path(__file__).parent / "fake_mcp_server.py"


def test_lists_each_servers_tools_and_says_which_can_change_things(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(
        home=tmp_path / "home",
        mcp_servers={
            "fake": McpServerConfig(command=sys.executable, args=[str(FAKE_SERVER)]),
            "gone": McpServerConfig(command=str(tmp_path / "no-such-program")),
        },
    )
    code = check_servers(config, {}, tmp_path)
    out = capsys.readouterr().out
    assert code == 1  # one didn't start
    assert "fake: ready" in out and "that can change things" in out
    assert "    mcp__fake__echo" in out  # read-only: no mark
    assert "✎ mcp__fake__fail" in out
    assert "gone: not started" in out and "couldn't start" in out
    assert "Its log:" in out


def test_says_how_to_add_one_when_there_are_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_servers(Config(home=tmp_path), {}, tmp_path) == 0
    assert "No MCP servers are set up" in capsys.readouterr().out
