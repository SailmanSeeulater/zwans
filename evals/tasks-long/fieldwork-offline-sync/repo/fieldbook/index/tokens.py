"""Turning records and queries into words for the search index."""

from fieldbook.text import words


def site_words(row: dict) -> set[str]:
    text = " ".join([row["name"], row.get("address", ""), row.get("region", ""),
                     row.get("notes", "")])
    return set(words(text)) | set(row.get("tags", []))


def asset_words(row: dict, site_name: str) -> set[str]:
    text = " ".join([row["name"], row.get("kind", ""), row.get("serial", ""), site_name])
    return set(words(text)) | set(row.get("tags", []))


def finding_words(row: dict) -> set[str]:
    text = " ".join([row["title"], row.get("notes", ""), row.get("severity", "")])
    return set(words(text)) | set(row.get("tags", []))


def matches(query_words: list[str], document: set[str]) -> bool:
    """Every word must be in the document; the last may be the start of a word."""
    if not query_words:
        return False
    *whole, last = query_words
    if any(word not in document for word in whole):
        return False
    return any(token.startswith(last) for token in document)
