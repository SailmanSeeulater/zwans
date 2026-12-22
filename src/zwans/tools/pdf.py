"""The PDF tool: Markdown or HTML made into a PDF, for a report someone will read or send.

The model writes what it knows how to write, Markdown (or HTML for full control over the
look), and Chromium lays it out and prints it, through Playwright, which the Browser tool
uses too. So tables, code, lists and images come out as a browser would show them, with a
plain print stylesheet, page numbers, and A4 or Letter paper.

The page is made from a file or text the model gave, so it's held in: scripts don't run,
and nothing loads from the network or the disk. It's shown at a made-up address that only
Zwans answers, with the files of the workspace read through the executor, so images come
from the workspace (by paths relative to the source file, or the root for text given
inline) and from nowhere else.

Playwright is optional: `pip install 'zwans[browser]'` and `playwright install chromium`.
The tool is offered only when it's installed.
"""

import html
import io
import mimetypes
from pathlib import PurePosixPath
from typing import Any, Literal
from urllib.parse import quote, unquote, urlparse

from pydantic import BaseModel, Field

from zwans.executor.base import Executor
from zwans.tools.base import ToolContext, ToolError, ToolOutput

MAX_SOURCE_BYTES = 5_000_000
# Where the page is shown. Nothing answers here but Zwans, which serves the workspace's files.
ORIGIN = "http://workspace.zwans-pdf.invalid"
PAGE = "/.zwans-page.html"
TIMEOUT = 30_000  # milliseconds for the page to load and print
Paper = Literal["A4", "Letter", "Legal", "A3", "A5"]

STYLE = """
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  font: 10.5pt/1.55 -apple-system, "Segoe UI", "Helvetica Neue", Arial, sans-serif;
  color: #1d2129; margin: 0;
}
h1, h2, h3, h4 { line-height: 1.25; margin: 1.4em 0 0.5em; break-after: avoid; }
h1 { font-size: 21pt; margin-top: 0; }
h2 { font-size: 15pt; padding-bottom: 0.2em; border-bottom: 1px solid #dde1e6; }
h3 { font-size: 12.5pt; }
p, ul, ol, table, pre, blockquote { margin: 0 0 0.8em; }
a { color: #0b63ce; text-decoration: none; }
code, pre { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; font-size: 9pt; }
code { background: #f1f3f5; padding: 0.1em 0.3em; border-radius: 3px; }
pre { background: #f6f8fa; padding: 0.8em 1em; border-radius: 6px; white-space: pre-wrap;
  overflow-wrap: anywhere; break-inside: avoid; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; break-inside: auto; }
th, td { border: 1px solid #dde1e6; padding: 0.35em 0.6em; text-align: left;
  vertical-align: top; }
th { background: #f1f3f5; font-weight: 600; }
tr { break-inside: avoid; }
blockquote { border-left: 3px solid #dde1e6; padding-left: 1em; color: #555d66; }
img { max-width: 100%; }
hr { border: 0; border-top: 1px solid #dde1e6; margin: 1.5em 0; }
"""

FOOTER = (
    '<div style="width:100%;font:8pt -apple-system,Arial,sans-serif;color:#8a9099;'
    'text-align:center;"><span class="pageNumber"></span> / <span class="totalPages"></span>'
    "</div>"
)


class PdfInput(BaseModel):
    path: str = Field(description="The PDF to write, relative to the workspace.")
    content: str = Field(
        default="", description="What goes in it, as Markdown (or HTML). Or give source."
    )
    source: str = Field(
        default="",
        description="A Markdown (.md) or HTML (.html) file in the workspace to make it from, "
        "instead of content.",
    )
    title: str = Field(default="", description="The document's title, in its properties.")
    paper: Paper = "A4"
    landscape: bool = False
    page_numbers: bool = Field(default=True, description="Number the pages at the bottom.")


class PdfTool:
    name = "PDF"
    description = (
        "Make a PDF from Markdown or HTML: a report, a summary, a handout, notes to send. "
        "Give the text in content, or a .md or .html file in source. Markdown gets a clean "
        "print style with tables, code blocks and images (paths relative to the source "
        "file); HTML with its own <style> controls the look. Paper is A4 or Letter, with "
        "page numbers. Scripts don't run and nothing loads from the web, so give images as "
        "workspace files. Check the result by Reading the PDF."
    )
    input_model = PdfInput
    read_only = False

    def source_paths(self, args: dict[str, Any]) -> list[str]:
        """The file it reads, judged as Read would be (policy/engine.py)."""
        source = args.get("source")
        return [source] if isinstance(source, str) and source else []

    async def run(self, args: PdfInput, ctx: ToolContext) -> ToolOutput:
        if not args.path.lower().endswith(".pdf"):
            raise ToolError(f"The file to write should end in .pdf; {args.path} doesn't.")
        if bool(args.content.strip()) == bool(args.source):
            raise ToolError("Give the text in content, or a file in source: one of them.")
        if args.source:
            data = await ctx.executor.read_bytes(args.source)
            if len(data) > MAX_SOURCE_BYTES:
                raise ToolError(f"{args.source} is over {MAX_SOURCE_BYTES // 1_000_000} MB.")
            text = data.decode("utf-8-sig", "replace")
            is_html = args.source.lower().endswith((".html", ".htm"))
            folder = ctx.executor.relative(args.source).rpartition("/")[0]
        else:
            text = args.content
            is_html = _looks_like_html(text)
            folder = ""
        base = f"{ORIGIN}/{quote(folder)}/" if folder else f"{ORIGIN}/"
        page = document(text, is_html, args.title, base)
        pdf = await print_pdf(page, ctx.executor, args)
        await ctx.executor.write_bytes(args.path, pdf)
        pages = count_pages(pdf)
        shape = f"{args.paper}{', landscape' if args.landscape else ''}"
        return ToolOutput(
            content=f"Wrote {args.path}: {pages} page{'s' if pages != 1 else ''}, {shape}, "
            f"{len(pdf) / 1000:,.0f} KB. Read it to check how it came out."
        )


def available() -> bool:
    """Whether Playwright is installed, so the tool can be offered."""
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return True


def _looks_like_html(text: str) -> bool:
    start = text.lstrip()[:200].lower()
    return start.startswith(("<!doctype html", "<html", "<body", "<head"))


def document(text: str, is_html: bool, title: str, base: str) -> str:
    """The page to print: HTML as given (with a base for its images), or Markdown made into
    HTML with the print style."""
    base_tag = f'<base href="{html.escape(base)}">'
    if is_html:
        if "<head>" in text.lower():
            index = text.lower().index("<head>") + len("<head>")
            return text[:index] + base_tag + text[index:]
        return base_tag + text
    body = markdown_html(text)
    heading = title or _first_heading(text)
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"{base_tag}<title>{html.escape(heading)}</title><style>{STYLE}</style></head>"
        f"<body>{body}</body></html>"
    )


def markdown_html(text: str) -> str:
    # markdown-it comes with rich, which Zwans already needs for the terminal.
    from markdown_it import MarkdownIt

    parser = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
    return str(parser.render(text))


def _first_heading(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


async def print_pdf(page_html: str, executor: Executor, args: PdfInput) -> bytes:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import Route, async_playwright
    except ImportError as exc:
        raise ToolError(
            "The PDF tool needs Playwright: pip install 'zwans[browser]', then "
            "playwright install chromium."
        ) from exc

    async def serve(route: Route) -> None:
        # The page, and files of the workspace at its made-up address; nothing else loads.
        url = route.request.url
        if url.startswith("data:"):
            await route.continue_()
            return
        path = _workspace_path(url)
        if path == PAGE.lstrip("/"):
            await route.fulfill(body=page_html, content_type="text/html; charset=utf-8")
            return
        if path is None:
            await route.abort()
            return
        try:
            body = await executor.read_bytes(path)
        except (OSError, ValueError):  # missing, or outside the workspace
            await route.fulfill(status=404, body="")
            return
        kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
        await route.fulfill(body=body, content_type=kind)

    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context(java_script_enabled=False)
                page = await context.new_page()
                await page.route("**/*", serve)
                await page.goto(ORIGIN + PAGE, wait_until="load", timeout=TIMEOUT)
                # Typed as bytes, as Playwright's own types say, which mypy doesn't see
                # where Playwright isn't installed.
                pdf: bytes = await page.pdf(
                    format=args.paper,
                    landscape=args.landscape,
                    print_background=True,
                    display_header_footer=args.page_numbers,
                    header_template="<span></span>",
                    footer_template=FOOTER if args.page_numbers else "<span></span>",
                    margin={"top": "18mm", "bottom": "20mm", "left": "16mm", "right": "16mm"},
                )
                return pdf
            finally:
                await browser.close()
    except PlaywrightError as exc:
        message = str(exc).splitlines()[0]
        if "Executable doesn't exist" in str(exc):
            message = "Chromium isn't installed for Playwright: run playwright install chromium"
        raise ToolError(f"Couldn't make the PDF: {message}.") from exc


def _workspace_path(url: str) -> str | None:
    """The workspace file a request at the made-up address is for, or None for anything
    else: another address, or a path that climbs out."""
    if not url.startswith(ORIGIN + "/"):
        return None
    path = unquote(urlparse(url).path).lstrip("/")
    parts = PurePosixPath(path).parts
    if not path or ".." in parts:
        return None
    return path


def count_pages(pdf: bytes) -> int:
    from pypdf import PdfReader

    try:
        return len(PdfReader(io.BytesIO(pdf)).pages)
    except Exception:  # the PDF is Chromium's; a count is only for the summary
        return 0
