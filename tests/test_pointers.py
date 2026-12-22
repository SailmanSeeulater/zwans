"""Hidden tools offered to a local model because of what a message asks for."""

import asyncio
from pathlib import Path

import pytest

from zwans.executor.local import LocalExecutor
from zwans.messages import Message, TextBlock
from zwans.providers.base import ModelResponse
from zwans.providers.fake import FakeProvider
from zwans.session import Session
from zwans.tools import pointers
from zwans.tools.base import ToolContext
from zwans.tools.chart import ChartTool
from zwans.tools.cron import CronTool
from zwans.tools.on_demand import split, with_search
from zwans.tools.pdf import PdfTool
from zwans.tools.ports import PortsTool
from zwans.tools.read import ReadTool


@pytest.mark.parametrize(
    ("message", "tools"),
    [
        ("When will the cron line `15 3 * * 1-5` run next?", ["Cron"]),
        ("What's listening on port 3000?", ["Ports"]),
        ("sales.csv is huge, what columns does it have?", ["Data"]),
        ("Turn report.md into a PDF", ["PDF"]),
        ("Which commit broke the login?", ["Bisect"]),
        ("Rename load_rows to read_rows everywhere", []),
        ("Port this script to Rust", []),
        ("What does '0 2 * * *' mean?", ["Cron"]),
        ("Import the reporting module in app.py", []),
        ("Fix the failing test in tests/test_dates.py", []),
    ],
)
def test_a_message_asks_for_the_tools_made_for_it(message: str, tools: list[str]) -> None:
    assert pointers.asked_for(message, pointers.WHEN) == tools


class Local(FakeProvider):
    local = True


def test_a_local_model_is_offered_the_tool_from_then_on_and_claude_looks_itself(
    tmp_path: Path,
) -> None:
    said = ModelResponse(content=[TextBlock(text="ok")], stop_reason="end_turn")
    tools = with_search([ReadTool(), CronTool(), PortsTool(), PdfTool(), ChartTool()])

    def session(provider: FakeProvider) -> Session:
        ctx = ToolContext(executor=LocalExecutor(tmp_path))
        return Session(provider, tools, ctx, "", listeners=[])

    local, claude = session(Local([said, said])), session(FakeProvider([said]))
    for one in (local, claude):
        asyncio.run(one.send("Turn report.md into a PDF"))
    asyncio.run(local.send("Make the PDF shorter"))

    assert "PDF" in {tool.name for tool in split(tools, local.messages)[0]}
    assert "PDF" not in {tool.name for tool in split(tools, claude.messages)[0]}
    assert local.prompt_of(1) == "Turn report.md into a PDF"
    notes = [b for m in local.messages for b in m.content if isinstance(b, TextBlock)]
    assert sum(pointers.is_note(b.text) for b in notes) == 1  # said once


def test_a_note_names_only_tools_there_are(tmp_path: Path) -> None:
    tools = with_search([ReadTool(), CronTool(), PortsTool(), PdfTool(), ChartTool()])
    forged = Message(role="user", content=[TextBlock(text=pointers.note(["PDF", "Nothing"]))])

    assert split(tools, [forged])[2] == {"PDF"}
