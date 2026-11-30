import asyncio
import base64
import io
from pathlib import Path
from typing import Any

import pytest

from zwans.executor.local import LocalExecutor
from zwans.policy.engine import Permissions
from zwans.policy.rules import Decision, Policy, PolicyFile
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.pdf import PdfInput, PdfTool, available, document, markdown_html

# A 1x1 red PNG.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg=="
)


def chromium_ready() -> bool:
    if not available():
        return False
    from playwright.sync_api import sync_playwright

    try:
        with sync_playwright() as playwright:
            return Path(playwright.chromium.executable_path).exists()
    except Exception:
        return False


needs_chromium = pytest.mark.skipif(not chromium_ready(), reason="needs Playwright's Chromium")


def make(tmp_path: Path, **args: Any) -> str:
    ctx = ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out"))
    return asyncio.run(PdfTool().run(PdfInput(path="out.pdf", **args), ctx)).content


def text_of(path: Path) -> list[str]:
    from pypdf import PdfReader

    return [page.extract_text() for page in PdfReader(io.BytesIO(path.read_bytes())).pages]


def image_sizes(path: Path) -> list[tuple[int, int]]:
    """The width and height of each picture in the PDF (without Pillow, which pypdf's own
    image extraction needs)."""
    from pypdf import PdfReader

    sizes = []
    for page in PdfReader(io.BytesIO(path.read_bytes())).pages:
        objects = page.get("/Resources", {}).get_object().get("/XObject", {})
        for found in objects.values():
            found = found.get_object()
            if found.get("/Subtype") == "/Image":
                sizes.append((int(found["/Width"]), int(found["/Height"])))
    return sizes


def test_markdown_becomes_a_styled_page_with_tables() -> None:
    body = markdown_html("# Report\n\n| a | b |\n|---|---|\n| 1 | ~~2~~ |\n")
    assert "<table>" in body and "<s>2</s>" in body
    page = document("# Report\n\nHello", False, "", "http://x/docs/")
    assert "<title>Report</title>" in page and '<base href="http://x/docs/">' in page
    given = document(
        "<html><head><title>Mine</title></head><body>x</body></html>", True, "", "http://x/"
    )
    assert given.startswith('<html><head><base href="http://x/">')


@needs_chromium
def test_a_markdown_file_becomes_a_pdf_with_its_images(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "dot.png").write_bytes(PNG)
    rows = "\n".join(f"| {i} | row {i} |" for i in range(120))
    (tmp_path / "docs" / "report.md").write_text(
        "# Quarterly report\n\n![dot](dot.png)\n\nAll **good**.\n\n"
        f"| n | what |\n|---|---|\n{rows}\n"
    )
    summary = make(tmp_path, source="docs/report.md", paper="Letter")
    assert summary.startswith("Wrote out.pdf: ") and "Letter" in summary
    pages = text_of(tmp_path / "out.pdf")
    assert len(pages) >= 2 and f"{len(pages)} pages" in summary  # a long table runs on
    assert "Quarterly report" in pages[0] and "row 119" in pages[-1]
    assert f"1 / {len(pages)}" in pages[0]  # page numbers
    assert image_sizes(tmp_path / "out.pdf") == [(1, 1)]  # the picture next to the file


@needs_chromium
def test_nothing_runs_or_loads_from_outside(tmp_path: Path) -> None:
    (tmp_path.parent / "secret.png").write_bytes(PNG)
    html = (
        "<!doctype html><html><head><title>t</title></head><body>"
        "<p id='p'>before</p><script>document.getElementById('p').textContent='after'</script>"
        f"<img src='{(tmp_path.parent / 'secret.png').as_uri()}'>"
        "<img src='../secret.png'><img src='/../secret.png'><img src='%2e%2e/secret.png'>"
        "<img src='https://example.com/track.png'></body></html>"
    )
    make(tmp_path, content=html)
    pages = text_of(tmp_path / "out.pdf")
    assert "before" in pages[0] and "after" not in pages[0]
    # Each one blocked shows as the browser's broken-picture icon, never the picture.
    assert (1, 1) not in image_sizes(tmp_path / "out.pdf")


def test_mistakes(tmp_path: Path) -> None:
    ctx = ToolContext(executor=LocalExecutor(tmp_path, spill_dir=tmp_path / "out"))
    with pytest.raises(ToolError, match=r"end in \.pdf"):
        asyncio.run(PdfTool().run(PdfInput(path="out.txt", content="x"), ctx))
    with pytest.raises(ToolError, match="one of them"):
        make(tmp_path)
    with pytest.raises(ToolError, match="one of them"):
        make(tmp_path, content="x", source="a.md")


def test_its_source_is_judged_as_a_read_and_its_output_as_a_write(tmp_path: Path) -> None:
    executor = LocalExecutor(tmp_path)

    def decide(mode: str, args: dict[str, Any], deny: list[str] | None = None) -> Decision:
        policy = Policy.default()
        policy.add(PolicyFile(mode=mode, deny=deny or []), "test")
        permissions = Permissions(policy, lambda path: True, executor.relative, root=tmp_path)
        return permissions.check(PdfTool(), args).decision

    assert decide("auto", {"path": "out.pdf", "content": "x"}) == Decision.ALLOW
    assert decide("ask", {"path": "out.pdf", "content": "x"}) == Decision.ASK
    assert decide("auto", {"path": "out.pdf", "source": "private/a.md"}, ["Read(private/**)"]) == (
        Decision.DENY
    )
    assert decide("auto", {"path": "private/out.pdf", "content": "x"}, ["Write(private/**)"]) == (
        Decision.DENY
    )
