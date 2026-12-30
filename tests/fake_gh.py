"""A `gh` for tests, answering about one pull request from state.json in FAKE_GH_DIR. Its
branch's commit is read from the bare repository standing in for GitHub, and each commit that
branch has had gets the next of `ci`'s lists of checks (the last one stays)."""

import json
import os
import re
import sys
import time
from pathlib import Path


def main(args: list[str]) -> int:
    folder = Path(os.environ["FAKE_GH_DIR"])
    # A file for each call: several come at once, and on Windows two that add to the same
    # file can write over each other.
    calls = folder / "calls"
    calls.mkdir(exist_ok=True)
    called = calls / f"{time.time_ns()}-{os.getpid()}.json"
    called.write_text(json.dumps(args), encoding="utf-8")
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    if state.get("fail"):
        sys.stderr.write(state["fail"])
        return 4
    if args[:2] == ["pr", "create"]:
        print(state["pr"]["url"])
    elif args[:2] == ["pr", "view"]:
        print(json.dumps(view(folder, state)))
    elif args[:2] == ["run", "view"] and "--log-failed" in args:
        log = state["logs"].get(args[args.index("--job") + 1])
        if log is None:
            sys.stderr.write("log not found")
            return 1
        sys.stdout.buffer.write(log.encode())
    elif args[:2] == ["api", "graphql"]:
        nodes = [
            {"isResolved": True, "comments": {"nodes": [{"databaseId": n}]}}
            for n in state["resolved"]
        ]
        threads = {"reviewThreads": {"nodes": nodes}}
        print(json.dumps({"data": {"repository": {"pullRequest": threads}}}))
    elif args[0] == "api":
        return api(args[-1], state)
    else:
        sys.stderr.write(f"unknown command {args}")
        return 1
    return 0


def view(folder: Path, state: dict) -> dict:  # type: ignore[type-arg]
    pr = state["pr"]
    ref = Path(state["origin"]) / "refs" / "heads" / pr["headRefName"]
    head = ref.read_text().strip()
    seen_file = folder / "heads.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else []
    if head not in seen:
        seen.append(head)
        seen_file.write_text(json.dumps(seen))
    checks = state["ci"][min(seen.index(head), len(state["ci"]) - 1)] if state["ci"] else []
    return {**pr, "headRefOid": head, "statusCheckRollup": checks}


def api(path: str, state: dict) -> int:  # type: ignore[type-arg]
    if match := re.search(r"/collaborators/([^/]+)/permission$", path):
        level = state["people"].get(match.group(1))
        if level is None:
            sys.stderr.write("gh: Not Found (HTTP 404)")
            return 1
        print(json.dumps({"permission": level}))
    elif match := re.search(r"/actions/jobs/(\d+)$", path):
        print(json.dumps(state["jobs"][match.group(1)]))
    elif "/check-runs" in path:
        print(json.dumps({"check_runs": state["base"]}))
    elif path.endswith("/status"):
        print(json.dumps({"statuses": state["base_statuses"]}))
    else:
        lists = {
            "issues": r"/issues/\d+/comments\?",
            "reviews": r"/reviews\?",
            "inline": r"/pulls/\d+/comments\?",
        }
        for key, pattern in lists.items():
            if re.search(pattern, path):
                print(json.dumps(state[key]))
                return 0
        sys.stderr.write(f"unknown path {path}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
