"""A path that starts with the way to the workspace, as a small model copies it."""

import asyncio
import sys
from pathlib import Path

import pytest

from zwans.executor.local import LocalExecutor, OutsideWorkspaceError

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="paths start with a drive there")


def test_it_means_the_file_in_the_workspace(tmp_path: Path) -> None:
    executor = LocalExecutor(tmp_path)
    copied = str(tmp_path.resolve() / "resume.md").lstrip("/")

    asyncio.run(executor.write_bytes(copied, b"hi"))

    assert (tmp_path / "resume.md").read_bytes() == b"hi"
    assert [p.name for p in tmp_path.iterdir()] == ["resume.md"]


def test_the_end_of_the_way_is_enough_when_its_two_folders_or_more(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "work" / "shop"
    root.mkdir(parents=True)
    executor = LocalExecutor(root)

    assert executor.resolve("work/shop/bill.html") == root / "bill.html"
    assert executor.resolve("work/shop/css/a.css") == root / "css" / "a.css"
    # A package named after its project, and a folder that's really there.
    assert executor.resolve("shop/main.py") == root / "shop" / "main.py"
    (root / "work").mkdir()
    assert executor.resolve("work/shop/bill.html") == root / "work" / "shop" / "bill.html"


def test_a_file_really_there_and_paths_elsewhere_are_left_as_they_are(tmp_path: Path) -> None:
    executor = LocalExecutor(tmp_path)
    nested = tmp_path / str(tmp_path.resolve() / "notes.md").lstrip("/")
    nested.parent.mkdir(parents=True)
    nested.write_text("here")

    assert executor.resolve(str(tmp_path.resolve() / "notes.md").lstrip("/")) == nested.resolve()
    assert executor.resolve("etc/hosts") == tmp_path.resolve() / "etc" / "hosts"
    with pytest.raises(OutsideWorkspaceError):
        executor.resolve("../outside.txt")
