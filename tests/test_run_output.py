"""`zwans run --output json|events`: standard output is JSON whatever happens."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse


def use(name: str, **args: Any) -> ModelResponse:
    block = ToolUseBlock(id=f"c_{name}", name=name, input=args)
    return ModelResponse(content=[block], stop_reason="tool_use", input_tokens=10, output_tokens=2)


def say(text: str) -> ModelResponse:
    return ModelResponse(
        content=[TextBlock(text=text)], stop_reason="end_turn", input_tokens=20, output_tokens=3
    )


class Zwans:
    """Runs the real command as a process of its own, as a script would."""

    def __init__(self, tmp_path: Path) -> None:
        self.workspace = tmp_path / "work"
        self.workspace.mkdir()
        self.script = tmp_path / "script.json"
        config = tmp_path / "config.toml"
        config.write_text("")
        self.env = {
            **os.environ,
            "ZWANS_HOME": str(tmp_path / "home"),
            "ZWANS_CONFIG": str(config),
        }

    def command(self, *options: str) -> list[str]:
        code = "from zwans.cli.app import app; app()"
        args = ["run", "Tidy up", "-w", str(self.workspace), "--fake-script", str(self.script)]
        return [sys.executable, "-c", code, *args, *options]

    def replies(self, *script: ModelResponse) -> None:
        self.script.write_text(json.dumps([r.model_dump(mode="json") for r in script]), "utf-8")

    def run(self, *options: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(*options),
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
            timeout=60,
        )


@pytest.fixture
def zwans(tmp_path: Path) -> Zwans:
    return Zwans(tmp_path)


def test_the_result_is_all_there_is_on_standard_output(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"), say("Wrote a “file”."))
    ran = zwans.run("--output", "json", "--mode", "auto")
    assert ran.returncode == 0, ran.stderr
    result = json.loads(ran.stdout)
    assert (result["type"], result["version"], result["status"]) == ("result", 1, "done")
    assert (result["text"], result["exit_code"]) == ("Wrote a “file”.", 0)
    assert result["error"] is None and result["refused"] == [] and result["waiting"] is None
    assert result["files"] == [{"path": "a.txt", "status": "added"}]
    assert result["usage"]["model_calls"] == 2 and result["usage"]["input_tokens"] == 30
    assert result["workspace"] == str(zwans.workspace.resolve())
    assert result["session"] in ran.stderr  # what Zwans says otherwise goes there


def test_events_come_a_line_each_with_the_result_last(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"), say("Done."))
    ran = zwans.run("-o", "events", "--mode", "auto")
    lines = [json.loads(line) for line in ran.stdout.splitlines()]
    kinds = [line["type"] for line in lines]
    assert kinds[0] == "turn_started" and kinds[-2:] == ["turn_ended", "result"]
    assert "tool_call_requested" in kinds and kinds.count("result") == 1
    assert all("time" in line for line in lines[:-1])


def test_what_needed_an_answer_is_listed_as_refused(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"), say("I couldn't."))
    ran = zwans.run("--output", "json", "--mode", "ask")
    result = json.loads(ran.stdout)
    assert (ran.returncode, result["exit_code"], result["status"]) == (4, 4, "refused")
    assert result["error"] is None  # the turn ended normally; this says what it didn't do
    [refused] = result["refused"]
    assert (refused["tool"], refused["arguments"]["path"]) == ("Write", "a.txt")
    assert "changes files" in refused["reason"]
    assert result["files"] == []


def test_a_schedules_run_says_what_it_waits_for(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"))
    ran = zwans.run("--output", "json", "--mode", "ask", "--schedule", "nightly")
    result = json.loads(ran.stdout)
    assert (ran.returncode, result["exit_code"], result["status"]) == (3, 3, "waiting")
    assert (result["waiting"]["tool"], result["waiting"]["call_id"]) == ("Write", "c_Write")


def test_a_run_that_fails_or_cant_start_still_gives_a_result(zwans: Zwans) -> None:
    zwans.replies()  # the model has nothing to say, which is an error
    ran = zwans.run("--output", "json")
    result = json.loads(ran.stdout)
    assert (ran.returncode, result["status"], result["exit_code"]) == (1, "failed", 1)
    assert "ran out of scripted responses" in result["error"]
    assert result["text"] == ""

    ran = zwans.run("--output", "json", "--rewind", "2")
    result = json.loads(ran.stdout)
    assert (ran.returncode, result["status"], result["session"]) == (2, "failed", None)
    assert "--resume" in result["error"]


def test_a_resumed_run_gives_its_own_text_and_files(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"), say("One."))
    first = json.loads(zwans.run("--output", "json", "--mode", "auto").stdout)
    zwans.replies(use("Write", path="b.txt", content="hi\n"), say("Two."))
    options = ("--output", "json", "--mode", "auto", "--resume", first["session"])
    second = json.loads(zwans.run(*options).stdout)
    assert second["session"] == first["session"]
    assert (second["text"], [f["path"] for f in second["files"]]) == ("Two.", ["b.txt"])


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no SIGTERM to handle")
def test_a_run_told_to_stop_says_it_was(zwans: Zwans) -> None:
    zwans.replies(use("Bash", command="sleep 30"), say("Never."))
    command = zwans.command("--output", "events", "--mode", "auto")
    with subprocess.Popen(
        command, env=zwans.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True
    ) as process:
        assert process.stdout is not None
        lines = []
        for line in process.stdout:
            lines.append(json.loads(line))
            if lines[-1]["type"] == "tool_call_requested":
                time.sleep(0.3)
                process.send_signal(signal.SIGTERM)
        assert process.wait(20) == 128 + signal.SIGTERM
    result = lines[-1]
    assert (result["type"], result["status"]) == ("result", "interrupted")
    assert result["exit_code"] == 143 and result["session"]


@pytest.mark.skipif(sys.platform == "win32", reason="a closed pipe is a different error there")
def test_a_reader_that_leaves_early_doesnt_stop_the_work(zwans: Zwans) -> None:
    zwans.replies(use("Write", path="a.txt", content="hi\n"), say("Done."))
    command = zwans.command("--output", "events", "--mode", "auto")
    with subprocess.Popen(
        command, env=zwans.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    ) as process:
        assert process.stdout is not None and process.stderr is not None
        process.stdout.close()
        said = process.stderr.read()
        assert process.wait(20) == 0, said
    assert (zwans.workspace / "a.txt").exists()
    assert "Traceback" not in said and "BrokenPipe" not in said
