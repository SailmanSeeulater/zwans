"""Check that every link in the library still answers: python evals/library/links.py [FILE ...]"""

import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[2] / "src" / "zwans" / "skills" / "library"
AGENT = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"}


def status(url: str) -> str:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=20) as r:
            return f"{r.status}" + (f" -> {r.url}" if r.url.rstrip("/") != url.rstrip("/") else "")
    except urllib.error.HTTPError as error:
        # These sites turn scripts away but open in a browser.
        return "blocked" if error.code in (401, 403, 405, 429, 999) else f"DEAD {error.code}"
    except OSError as error:
        return f"DEAD {error}"


def main() -> int:
    files = [Path(a) for a in sys.argv[1:]] or sorted(LIBRARY.rglob("*.md"))
    text = "\n".join(f.read_text(encoding="utf-8") for f in files)
    urls = sorted({u.rstrip(".,") for u in re.findall(r"https?://[^\s)>\"'`|]+", text)})
    with ThreadPoolExecutor(12) as pool:
        found = dict(zip(urls, pool.map(status, urls), strict=True))
    for url, answer in found.items():
        if answer != "200":
            print(f"{answer:12} {url}")
    dead = sum(a.startswith("DEAD") for a in found.values())
    print(f"{len(urls)} links, {dead} dead")
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
