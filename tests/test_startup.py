"""What starting Zwans loads. Every command waits for these imports, `zwans --version` too."""

import subprocess
import sys

# Loaded by what needs them: Anthropic's library by a session on Claude, the web server by
# `zwans serve`. Together they were 60% of the work of starting.
LATER = ("anthropic", "fastapi", "uvicorn", "playwright")


def test_starting_leaves_the_big_libraries_for_whoever_needs_them() -> None:
    code = f"import sys, zwans.cli.app; print([m for m in {LATER} if m in sys.modules])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"
