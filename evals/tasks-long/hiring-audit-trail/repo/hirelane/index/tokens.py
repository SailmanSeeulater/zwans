"""Turning records into the words the search index files them under."""

from hirelane.text import digits, words


def candidate_words(candidate: dict) -> set[str]:
    found = set(words(candidate["name"]))
    for address in candidate["emails"]:
        found.add(address.casefold())
        found.update(words(address.replace("@", " ").replace(".", " ")))
    if candidate.get("phone"):
        found.add(digits(candidate["phone"]))
    found.update(candidate.get("tags", []))
    if candidate.get("source"):
        found.update(words(candidate["source"]))
    return {word for word in found if word}


def text_words(text: str) -> set[str]:
    return set(words(text))
