"""Whether a file the model just wrote parses, said in the call's result.

A model that has written a page believes it works. qwen3.5:4b ended a turn with "all the
functionality you asked for" over a page whose script had a syntax error, so no button on it
did anything. A language server would have said so where one is installed (lsp/), but none reads the
scripts in an HTML file, and most machines have none. This needs nothing but Python, and Node
for JavaScript when it's there.

Files are only parsed, never run: Python with `ast`, JSON and TOML with their readers, and
JavaScript, on its own or in an HTML file, with `node --check`.
"""

import ast
import asyncio
import json
import os
import re
import tempfile
import tomllib
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

from zwans.executor.local import find_program

SCRIPT = (".js", ".mjs", ".cjs")
PAGE = (".html", ".htm")
CHECKED = (".py", ".json", ".toml", *SCRIPT, *PAGE)
NODE_SECONDS = 5.0
MAX_CHARS = 500_000  # a longer file is data or a bundle, not something the model wrote
MAX_SHOWN = 3
# Types of <script> that hold JavaScript. Others hold data or templates.
JAVASCRIPT = {"", "text/javascript", "application/javascript", "module"}
# const $ = (id) => document.getElementById(id), or the same with querySelector
SHORTCUT = re.compile(
    r"\b(?:const|let|var)\s+([\w$]+)\s*=\s*\(?(\w+)\)?\s*=>\s*"
    r"document\.(getElementById|querySelector)\(\s*\2\s*\)"
)
TEMPLATE = re.compile(r"\{\{|\{%|<%|<\?")  # filled in by a server before it's JavaScript
# Looking up one element by id, class or tag. A missing one stops the script when
# it's used. A lookup in an `if` or followed by `?.` expects that, and is let be.
LOOKUP = re.compile(
    r"""(?<!if \()(?<!if\()\b(?:getElementById\(\s*(["'`])(?P<id>[\w#. -]+)\1\s*\)"""
    r"""|document\.querySelector\(\s*(["'`])(?P<one>[\w#. -]+)\3\s*\))(?!\s*\?\.)"""
)

# What a call to a function by its bare name looks like, and the names a browser defines.
CALL = re.compile(r"(?<![\w$.#])([A-Za-z_$][\w$]*)\(")
# Comments, strings and regular expressions, whose words aren't code.
NOT_CODE = re.compile(
    r"""/\*.*?\*/|(?<![:\\])//[^\n]*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'"""
    r"""|(?<=[(,=:\[!&|?{};\n])\s*/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*""",
    re.S,
)
KNOWN = frozenset(
    """if for while switch catch function return typeof await async new delete void in of do else
    case throw with yield super import constructor get set static
    alert confirm prompt print open close stop focus blur fetch atob btoa structuredClone
    setTimeout clearTimeout setInterval clearInterval setImmediate queueMicrotask
    requestAnimationFrame cancelAnimationFrame requestIdleCallback cancelIdleCallback
    getComputedStyle getSelection matchMedia scroll scrollTo scrollBy postMessage reportError
    addEventListener removeEventListener dispatchEvent createImageBitmap moveTo moveBy
    resizeTo resizeBy find importScripts require define
    parseInt parseFloat isNaN isFinite encodeURIComponent decodeURIComponent encodeURI
    decodeURI escape unescape eval""".split()  # noqa: SIM905
)


async def problem(path: str, text: str) -> str:
    """What stops `text`, the contents of the file at `path`, from parsing, or "" when nothing
    does or its kind isn't checked."""
    suffix = PurePosixPath(path).suffix.lower()
    text = text.removeprefix("\ufeff")
    if suffix not in CHECKED or len(text) > MAX_CHARS or not text.strip():
        return ""
    try:
        if suffix == ".py":
            ast.parse(text)
        elif suffix == ".json":
            if not _has_comments(path):
                json.loads(text)
        elif suffix == ".toml":
            tomllib.loads(text)
    except SyntaxError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    except json.JSONDecodeError as exc:
        return f"line {exc.lineno}: {exc.msg}"
    except (tomllib.TOMLDecodeError, ValueError, RecursionError) as exc:
        return str(exc)
    if suffix in SCRIPT:
        kinds = (".mjs", ".cjs") if suffix == ".js" else (suffix,)  # .js can be either
        for kind in kinds:
            wrong = await _javascript(text, kind)
            # A .js file can also hold JSX, which a build step turns into JavaScript.
            if not wrong or "Unexpected token '<'" in wrong:
                return ""
        return wrong
    if suffix in PAGE:
        return await _page(text)
    return ""


def note(path: str, found: str) -> str:
    """How a call's result says so."""
    return (
        f"[Zwans: {path} doesn't work as it is. {found}. "
        "Fix it before you finish, unless that's on purpose.]"
    )


def _has_comments(path: str) -> bool:
    """Whether this is a .json file whose own readers allow comments."""
    parts = PurePosixPath(path)
    return parts.name.startswith(("tsconfig", "jsconfig", ".")) or ".vscode" in parts.parts


class _Scripts(HTMLParser):
    """The JavaScript written in a page, with the line each piece starts on, and its ids."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[tuple[int, bool, str]] = []  # line, whether it's a module, text
        # "#id", ".class" and "tag" of everything on it, and the tags a browser adds
        self.names = {"html", "head", "body", "tbody"}
        self.handlers: list[str] = []  # onclick="..." and the like
        self.elsewhere = False  # whether a script from another file can add to it
        self.links: dict[str, None] = {}  # the places on it that links go to
        self._open: tuple[bool, bool] | None = None  # whether it's JavaScript, and a module

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        self.names.add(tag)
        if given.get("id"):
            self.names.add(f"#{given['id']}")
        self.names.update(f".{name}" for name in (given.get("class") or "").split())
        self.handlers += [value for name, value in attrs if name.startswith("on") and value]
        link = given.get("href") or ""
        if tag == "a" and re.fullmatch(r"#[\w-]+", link) and link != "#top":
            self.links[link] = None
        if tag == "script":
            self.elsewhere = self.elsewhere or "src" in given
            kind = (given.get("type") or "").strip().lower()
            self._open = (kind in JAVASCRIPT and "src" not in given, kind == "module")

    def handle_data(self, data: str) -> None:
        if self._open is not None and self._open[0]:
            self.scripts.append((self.getpos()[0], self._open[1], data))

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._open = None


async def _page(text: str) -> str:
    page = _Scripts()
    page.feed(text)
    page.close()
    found = []
    if page._open is not None:
        found.append("Its last <script> is never closed: the file seems to be cut off")
    page.scripts = [each for each in page.scripts if not TEMPLATE.search(each[2])]
    for line, module, script in page.scripts:
        # Lines before it, so that the error's line is the page's.
        wrong = await _javascript("\n" * (line - 1) + script, ".mjs" if module else ".cjs")
        if wrong:
            found.append(f"A script in it doesn't parse, so none of it runs: {wrong}")
    code = _written_out("\n".join(script for _, _, script in page.scripts))
    if page.elsewhere or TEMPLATE.search(text):
        return ". ".join(found[:MAX_SHOWN])  # parts of the page come from elsewhere
    rest = LOOKUP.sub("", code)
    lookups = list(LOOKUP.finditer(code))
    asked = dict.fromkeys(m["one"] or f"#{m['id']}" for m in lookups)
    if selectors := [m["id"] for m in lookups if m["id"] and re.search("[ #]", m["id"])]:
        listed = ", ".join(f"`{each}`" for each in dict.fromkeys(selectors))
        found.append(
            f"Its script gives getElementById {listed}, which finds nothing: it takes one id, "
            "without a #"
        )
        asked = {each: None for each in asked if each[1:] not in selectors}
    if absent := [each for each in asked if _is_absent(each, page.names, rest)]:
        listed = ", ".join(f"`{each}`" for each in absent[:6])
        found.append(f"Its script looks up {listed}, which isn't on the page")
    if undefined := _undefined("\n".join([code, *page.handlers])):
        listed = ", ".join(f"{name}()" for name in undefined[:6])
        found.append(f"Its script calls {listed}, which isn't defined anywhere")
    if astray := [i for i in page.links if i not in page.names and not _makes(rest, i[1:])]:
        listed = ", ".join(astray[:6])
        found.append(f"It links to {listed}, but nothing on the page has that id")
    return ". ".join(found[:MAX_SHOWN])


def _written_out(code: str) -> str:
    """The code with its own shortcut for looking an element up, `$("list")`, written out."""
    for short, _, whole in SHORTCUT.findall(code):
        code = re.sub(rf"(?<![\w$.]){re.escape(short)}(?=\(\s*[\"'`])", f"document.{whole}", code)
    return code


def _only_code(code: str) -> str:
    """JavaScript without its comments, strings, regular expressions and the text of its
    template strings, whose `${...}` parts are code and stay."""
    kept: list[str] = []
    open_braces: list[int] = []  # for each template string being read, the braces open in its code
    at, in_text = 0, False
    while at < len(code):
        char = code[at]
        if in_text:
            if char == "\\":
                at += 1
            elif char == "`":
                in_text = False
                open_braces.pop()
            elif code.startswith("${", at):
                in_text = False
                open_braces[-1] = 1
                at += 1
                kept.append(" ")
            at += 1
            continue
        if skipped := NOT_CODE.match(code, at):
            at = skipped.end()
            kept.append(" ")
            continue
        at += 1
        if char == "`":
            in_text = True
            open_braces.append(0)
        elif open_braces and char in "{}":
            open_braces[-1] += 1 if char == "{" else -1
            in_text = open_braces[-1] == 0
        kept.append(" " if char == "`" or in_text else char)
    return "".join(kept)


def _undefined(code: str) -> list[str]:
    """The functions a page's scripts call by bare name and nothing defines. Any other mention
    of the name counts as defining it (a variable, a parameter, a method), and names in capitals
    are left out, since a browser has hundreds of those."""
    plain = _only_code(code)
    absent = []
    for name in dict.fromkeys(CALL.findall(plain)):
        if name in KNOWN or name[0].isupper():
            continue
        word = re.escape(name)
        called = rf"(?<![\w$.#]){word}\((?!(?:[^()]|\([^()]*\))*\)\s*\{{)"
        if not re.search(rf"(?<![\w$.#]){word}(?![\w$])", re.sub(called, " ", plain)):
            absent.append(name)
    return absent


def _is_absent(selector: str, names: set[str], code: str) -> bool:
    """Whether some part of a selector such as "main .row" matches nothing on the page, nor
    anything its scripts make."""
    parts = re.findall(r"[#.]?[\w-]+", selector)
    return any(
        part not in names and part.lower() not in names and not _makes(code, part.lstrip("#."))
        for part in parts
    )


def _makes(code: str, name: str) -> bool:
    """Whether a script names an id, class or tag somewhere other than in a lookup: in a string of
    its own, or in an attribute of HTML it writes."""
    word = re.escape(name)
    alone = rf"""["'`]{word}["'`\s]|\s{word}["'`]"""
    return re.search(rf"""{alone}|<{word}\b|(?:id|class)=[^>]*\b{word}\b""", code) is not None


async def _javascript(text: str, suffix: str) -> str:
    """The first syntax error Node finds, or "" with none or without Node."""
    try:
        node = find_program("node")
    except FileNotFoundError:
        return ""
    with tempfile.TemporaryDirectory(prefix="zwans-syntax-") as folder:
        file = Path(folder, f"script{suffix}")
        file.write_text(text, encoding="utf-8")
        # An environment of its own: NODE_OPTIONS can make Node load and run something.
        env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        try:
            process = await asyncio.create_subprocess_exec(
                node,
                "--check",
                str(file),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                cwd=folder,
                env=env,
            )
        except OSError:
            return ""
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), NODE_SECONDS)
        except TimeoutError:
            process.kill()
            await process.wait()
            return ""
    if process.returncode == 0:
        return ""
    said = stderr.decode("utf-8", "replace")
    where = re.search(rf"script\{suffix}:(\d+)", said)
    what = re.search(r"^SyntaxError: (.+)$", said, re.M)
    if what is None:
        return ""  # Node itself failed
    line = f"line {where[1]}: " if where else ""
    near = said.splitlines()[1].strip()[:120] if where and len(said.splitlines()) > 1 else ""
    return f"{line}{what[1]}" + (f", at `{near}`" if near else "")
