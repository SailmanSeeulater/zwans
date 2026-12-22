"""A tiny language server for tests: it speaks LSP over stdio and knows a toy Python.

- Diagnostics: an error wherever `undefined_name` appears, a warning wherever `WARN` does.
  They're published twice per change, as pyright does (syntax first, then types).
- definition: the line `def <name>` or `class <name>` in any open document.
- references: every whole-word use of the name in the open documents.
- hover: "<name>: a toy hover".
- documentSymbol: `class` and `def` lines, methods nested under their class.
- workspace/symbol: the same, across open documents, filtered by the query.
- prepareRename: the name's range, or null on a keyword.
- rename: every whole-word use of the name in the .py files of the workspace (the open
  documents as the client sent them, the rest as they are on disk), as documentChanges with
  each open document's version. A file named after the name is moved to the new name.

It writes to stderr at the start, which a client must keep out of the messages, and asks the
client for its configuration once initialized. FAKE_LSP_SILENT=1 makes it publish nothing.
FAKE_LSP_NO_RENAME=1 makes it unable to rename; FAKE_LSP_STALE=1 gives a rename's edits an
old version of each open document; FAKE_LSP_OUTSIDE=<path> adds an edit to that file.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

documents: dict[str, str] = {}
versions: dict[str, int] = {}
root: list[Path] = []  # the workspace, once initialized
SILENT = os.environ.get("FAKE_LSP_SILENT") == "1"
KEYWORDS = {"def", "class", "return", "import", "self"}


def read() -> dict[str, Any] | None:
    length = None
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        name, _, value = line.decode().partition(":")
        if name.lower() == "content-length":
            length = int(value)
    assert length is not None
    message: dict[str, Any] = json.loads(sys.stdin.buffer.read(length))
    return message


def send(message: dict[str, Any]) -> None:
    body = json.dumps(message).encode()
    sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
    sys.stdout.buffer.flush()


def publish(uri: str) -> None:
    if SILENT:
        return
    found = []
    for number, line in enumerate(documents[uri].split("\n")):
        for match in re.finditer(r"undefined_name", line):
            found.append(diagnostic(number, match.start(), '"undefined_name" is not defined', 1))
        for match in re.finditer(r"WARN", line):
            found.append(diagnostic(number, match.start(), "a warning", 2))
    send(
        {
            "jsonrpc": "2.0",
            "method": "textDocument/publishDiagnostics",
            "params": {"uri": uri, "diagnostics": []},
        }
    )
    send(
        {
            "jsonrpc": "2.0",
            "method": "textDocument/publishDiagnostics",
            "params": {"uri": uri, "diagnostics": found},
        }
    )


def diagnostic(line: int, column: int, message: str, severity: int) -> dict[str, Any]:
    return {
        "range": {
            "start": {"line": line, "character": column},
            "end": {"line": line, "character": column + 4},
        },
        "message": message,
        "severity": severity,
        "code": "reportUndefinedVariable" if severity == 1 else None,
        "source": "fake",
    }


def word_at(uri: str, position: dict[str, Any]) -> str:
    line = documents[uri].split("\n")[position["line"]]
    start = end = position["character"]
    while start > 0 and (line[start - 1].isalnum() or line[start - 1] == "_"):
        start -= 1
    while end < len(line) and (line[end].isalnum() or line[end] == "_"):
        end += 1
    return str(line[start:end])


def location(uri: str, line: int, column: int, length: int) -> dict[str, Any]:
    return {
        "uri": uri,
        "range": {
            "start": {"line": line, "character": column},
            "end": {"line": line, "character": column + length},
        },
    }


def symbols(uri: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for number, line in enumerate(documents[uri].split("\n")):
        match = re.match(r"(\s*)(class|def) (\w+)", line)
        if not match:
            continue
        where = location(uri, number, len(match.group(1)), len(match.group(0)))["range"]
        symbol = {
            "name": match.group(3),
            "kind": 5 if match.group(2) == "class" else 12,
            "range": where,
            "selectionRange": where,
            "children": [],
        }
        if match.group(1) and found:
            symbol["kind"] = 6
            found[-1]["children"].append(symbol)
        else:
            found.append(symbol)
    return found


def uri_path(uri: str) -> Path:
    return Path(url2pathname(unquote(urlparse(uri).path)))


def workspace_texts() -> dict[str, str]:
    """Every .py file in the workspace, by URI: the open ones as the client sent them."""
    texts: dict[str, str] = {}
    me = Path(__file__).resolve()
    for path in sorted(root[0].rglob("*.py")) if root else []:
        if path.resolve() != me:
            texts[path.as_uri()] = path.read_text(encoding="utf-8")
    for uri, text in documents.items():
        texts[uri] = text
    return texts


def rename(params: dict[str, Any]) -> object:
    name = word_at(params["textDocument"]["uri"], params["position"])
    new = params["newName"]
    changes: list[dict[str, Any]] = []
    stale = os.environ.get("FAKE_LSP_STALE") == "1"
    for uri, text in workspace_texts().items():
        edits = [
            {**location(uri, number, match.start(), len(name)), "newText": new}
            for number, line in enumerate(text.split("\n"))
            for match in re.finditer(rf"\b{name}\b", line)
        ]
        for edit in edits:
            del edit["uri"]
        version = versions.get(uri)
        if version is not None and stale:
            version -= 1
        if edits:
            changes.append({"textDocument": {"uri": uri, "version": version}, "edits": edits})
        path = uri_path(uri)
        if path.stem == name:
            target = path.with_name(f"{new}{path.suffix}")
            changes.append({"kind": "rename", "oldUri": uri, "newUri": target.as_uri()})
    outside = os.environ.get("FAKE_LSP_OUTSIDE")
    if outside:
        edit = {**location("", 0, 0, 0), "newText": new}
        del edit["uri"]
        uri = Path(outside).as_uri()
        changes.append({"textDocument": {"uri": uri, "version": None}, "edits": [edit]})
    return {"documentChanges": changes}


def answer(method: str, params: dict[str, Any]) -> object:
    if method == "initialize":
        root.append(uri_path(params["rootUri"]))
        capabilities: dict[str, Any] = {
            "textDocumentSync": 1,
            "definitionProvider": True,
            "referencesProvider": True,
            "hoverProvider": True,
            "documentSymbolProvider": True,
            "workspaceSymbolProvider": True,
            "renameProvider": {"prepareProvider": True},
        }
        if os.environ.get("FAKE_LSP_NO_RENAME") == "1":
            del capabilities["renameProvider"]
        return {"capabilities": capabilities}
    if method == "textDocument/prepareRename":
        uri, position = params["textDocument"]["uri"], params["position"]
        name = word_at(uri, position)
        if not name or name in KEYWORDS:
            return None
        start = documents[uri].split("\n")[position["line"]].find(name)
        return location(uri, position["line"], start, len(name))["range"]
    if method == "textDocument/rename":
        return rename(params)
    if method == "textDocument/definition":
        name = word_at(params["textDocument"]["uri"], params["position"])
        for uri, text in documents.items():
            for number, line in enumerate(text.split("\n")):
                match = re.search(rf"(def|class) ({name})\b", line)
                if match:
                    return [location(uri, number, match.start(2), len(name))]
        return []
    if method == "textDocument/references":
        name = word_at(params["textDocument"]["uri"], params["position"])
        return [
            location(uri, number, match.start(), len(name))
            for uri, text in documents.items()
            for number, line in enumerate(text.split("\n"))
            for match in re.finditer(rf"\b{name}\b", line)
        ]
    if method == "textDocument/hover":
        name = word_at(params["textDocument"]["uri"], params["position"])
        return {"contents": {"kind": "markdown", "value": f"{name}: a toy hover"}}
    if method == "textDocument/documentSymbol":
        return symbols(params["textDocument"]["uri"])
    if method == "workspace/symbol":
        return [
            {"name": s["name"], "kind": s["kind"], "location": {"uri": uri, "range": s["range"]}}
            for uri in documents
            for s in symbols(uri)
            if params["query"] in s["name"]
        ]
    return None


def main() -> None:
    sys.stderr.write("fake language server starting\n")
    sys.stderr.flush()
    while (message := read()) is not None:
        method, params = message.get("method"), message.get("params") or {}
        if "id" in message and method is None:
            continue  # the client's answer to our configuration request
        if method == "initialized":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": "config-1",
                    "method": "workspace/configuration",
                    "params": {"items": [{"section": "python"}]},
                }
            )
        elif method == "textDocument/didOpen":
            document = params["textDocument"]
            documents[document["uri"]] = document["text"]
            versions[document["uri"]] = document["version"]
            publish(document["uri"])
        elif method == "textDocument/didChange":
            uri = params["textDocument"]["uri"]
            documents[uri] = params["contentChanges"][-1]["text"]
            versions[uri] = params["textDocument"]["version"]
            publish(uri)
        elif method == "textDocument/didClose":
            uri = params["textDocument"]["uri"]
            documents.pop(uri, None)
            versions.pop(uri, None)
        elif method == "exit":
            return
        elif "id" in message:
            result = answer(str(method), params)
            send({"jsonrpc": "2.0", "id": message["id"], "result": result})


if __name__ == "__main__":
    main()
