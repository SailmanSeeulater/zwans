"""Source code coloured by what its words are, as spans."""

from collections.abc import Callable, Iterator
from functools import lru_cache

from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
from pygments.token import Comment, Keyword, Name, Number, Operator, String, _TokenType
from pygments.util import ClassNotFound

from zwans.cli.tui.text import Span

MAX_COLOURED = 60_000  # characters: a bigger piece is shown plain, as colouring it takes a while


@lru_cache(maxsize=64)
def _named(language: str) -> Lexer | None:
    try:
        return get_lexer_by_name(language, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


@lru_cache(maxsize=256)
def _for_file(name: str) -> Lexer | None:
    try:
        return get_lexer_for_filename(name, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def _style(token: _TokenType) -> str:
    if token in Comment:
        return "class:tok.comment"
    if token in String:
        return "class:tok.string"
    if token in Number or token in Keyword.Constant:
        return "class:tok.number"
    if token in Keyword or token in Operator.Word:
        return "class:tok.keyword"
    if token in Name.Function or token in Name.Class:
        return "class:tok.name"
    return ""


def coloured(source: str, language: str = "", path: str = "") -> list[list[Span]]:
    """`source`, already cleaned, as rows of spans: one for each of its lines."""
    lexer = _named(language.lower()) if language else None
    if lexer is None and path:
        lexer = _for_file(path.rpartition("/")[2])
    if lexer is None or len(source) > MAX_COLOURED:
        return [[("", line)] for line in source.split("\n")]
    rows: list[list[Span]] = [[]]
    for style, text in _tokens(lexer.get_tokens, source):
        first, *others = text.split("\n")
        if first:
            rows[-1].append((style, first))
        for line in others:
            rows.append([(style, line)] if line else [])
    return rows


def _tokens(lex: Callable[[str], Iterator[tuple[_TokenType, str]]], source: str) -> Iterator[Span]:
    for token, text in lex(source):
        yield _style(token), text
