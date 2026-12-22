"""Do the library's tasks with a local model, with and without the library, and score each.

    python evals/library/run.py OUT --models ollama/qwen3-coder:30b --arms without,with --repeats 2

Each attempt gets an empty folder and a Zwans home of its own, so your settings, skills and MCP
servers don't take part. OUT keeps every folder, transcript, screenshot and results.jsonl;
finished attempts are skipped when it's run again.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from score import score  # noqa: E402

ZWANS = Path(sys.executable).with_name("zwans")
# A webpage of nothing scores 1 of its 1 checks; count what the full list would have been.
TOTALS = {
    "website": 28,
    "website-2": 28,
    "website-3": 28,
    "website-4": 28,
    "ui": 23,
    "ui-2": 24,
    "ui-3": 21,
    "ui-4": 21,
    "ui-5": 23,
    "ui-6": 21,
    "ui-7": 21,
    "ui-8": 23,
    "ui-9": 21,
    "resume": 18,
    "resume-2": 18,
}


def attempt(out: Path, model: str, arm: str, task: str, n: int, timeout: int) -> dict[str, object]:
    stem = f"{model.split('/')[-1].replace(':', '-')}.{arm}.{task}.{n}"
    folder, home = out / stem, out / "homes" / stem
    for path in (folder, home):
        shutil.rmtree(path, ignore_errors=True)
    (home / ".zwans").mkdir(parents=True)
    settings = f'model = "{model}"\nbuiltin_skills = {"false" if arm == "without" else "true"}\n'
    (home / ".zwans" / "config.toml").write_text(settings)
    files = HERE / "tasks" / task / "files"
    shutil.copytree(files, folder) if files.is_dir() else folder.mkdir()
    prompt = (HERE / "tasks" / task / "prompt.md").read_text(encoding="utf-8")
    started = time.time()
    try:
        done = subprocess.run(
            [str(ZWANS), "run", "--mode", "auto", "--model", model, "-w", str(folder), prompt],
            env={**os.environ, "HOME": str(home)},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        code, said = done.returncode, (done.stdout + done.stderr)[-1500:]
    except subprocess.TimeoutExpired:
        code, said = -1, "timed out"
    tools = []
    for file in (home / ".zwans" / "transcripts").glob("*.jsonl"):
        for line in file.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event.get("type") == "tool_call_requested":
                args = event.get("args") or {}
                tools.append(
                    [event["name"], args.get("name"), args.get("file") or args.get("path")]
                )
    checks = score(task, folder, out / "shots", stem)
    return {
        "model": model, "arm": arm, "task": task, "n": n, "seconds": round(time.time() - started),
        "exit": code, "passed": sum(checks.values()), "of": TOTALS[task],
        "failed": [name for name, ok in checks.items() if not ok],
        "skills": [t[1:] for t in tools if t[0] == "Skill"],
        "tools": [t[0] for t in tools], "said": said,
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--models", required=True)
    parser.add_argument("--arms", default="without,with")
    parser.add_argument("--tasks", default="website,ui,resume")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=1200)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    old = (
        [json.loads(line) for line in results.read_text().splitlines()] if results.is_file() else []
    )
    seen = {(r["model"], r["arm"], r["task"], r["n"]) for r in old}
    for model in args.models.split(","):
        for n in range(1, args.repeats + 1):
            for task in args.tasks.split(","):
                for arm in args.arms.split(","):
                    if (model, arm, task, n) in seen:
                        continue
                    row = attempt(out, model, arm, task, n, args.timeout)
                    with results.open("a") as file:
                        file.write(json.dumps(row) + "\n")
                    score_line = f"{row['passed']}/{row['of']} in {row['seconds']}s"
                    print(f"{model} {arm} {task} #{n}: {score_line} "
                          f"skills={row['skills']} failed={row['failed']}", flush=True)  # fmt: skip


if __name__ == "__main__":
    main()
