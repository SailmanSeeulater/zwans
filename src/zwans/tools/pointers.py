"""Which hidden tools a message asks for, so a small model gets them without looking.

Most tools are loaded only when the model asks (on_demand.py), and Claude does. A small model
hardly ever looks: given 16 requests that each needed one, qwen3.5:4b found it 5 times, and
otherwise made do with Bash or said it couldn't. So for a model on this machine, a message with
the words below has the tool offered from the start of its turn, and a note says so. An
embedding model finds nearly twice as many (meaning.py); this is for when there's none, or it
finds nothing.

The words are matched as a skill's `when` is (ext/skills.py). They're kept narrow: a tool
offered for nothing is one more to choose from, and to read.
"""

import re
from collections.abc import Collection

from zwans.ext.skills import word_pattern

MARK = "<tools_ready>"
MOST = 2  # tools offered for one message: more is a sign the words were too loose

WHEN = {
    "Cron": ["cron|crontab"],
    "Ports": ["which port|what port|open port|on port|TCP port|TCP|listening on"],
    "PDF": ["PDF"],
    "Audit": [
        "vulnerability|vulnerabilities|CVE|security issue|known issue|outdated ... dependency|dependencies|package|lockfile",
        "dependency|dependencies|package|lockfile ... vulnerability|vulnerabilities|CVE|security issue|known issue",
    ],
    "Packages": [
        "latest|newest|most recent|current ... version|release|update ... of|for",
        "on PyPI|on npm|crates.io",
    ],
    "Data": ["*.csv|*.tsv|*.xlsx|*.parquet|*.jsonl|spreadsheet|CSV|TSV|Excel|Parquet|JSON Lines|JSONL"],
    "Bisect": [
        "which commit|what commit|the commit|exact commit ... broke|broken|break|bug|caused|introduced|fail|regression",
        "bisect",
        "when did ... break|stop working|start failing",
    ],
    "Logs": ["*.log|log file|server log|error log|the logs"],
    "CI": ["GitHub Action", "CI|workflow run|pipeline|the build ... fail|failed|failing|failure|red|broke|broken|wrong"],
    "Database": ["*.db|*.sqlite|*.sqlite3|SQL query", "tables|table|rows|columns ... database|*.db", "database ... tables|table|rows|columns|schema", "schema ... database"],
    "ImageDiff": [
        "compare|difference|differences|differ|different|changed ... image|screenshot|picture|*.png|*.jpg",
        "image|screenshot|picture|*.png|*.jpg ... compare|difference|differences|differ|different|changed",
    ],
    "Profile": [
        "profile|bottleneck|performance analysis",
        "why|what|which|find|speed ... slow|slowest|takes the time|take the time|taking so long|most time|most CPU|time hog",
        "script|function|code ... performance|most time|most CPU|slow|slowest",
    ],
    "Archive": ["unzip|unpack|unpacking|untar|decompress", "extract ... *.zip|*.tar|*.gz|*.tgz|archive"],
    "Browser": ["localhost|127.0.0.1|in the browser|in a browser|in my browser"],
    "Memory": [
        "remember|keep in mind|make a note|note for next time",
        "save|keep|write down|capture|note ... for later|next session|next time|handy",
    ],
    "Chart": ["bar chart|line chart|pie chart|chart|graph|plot"],
    "Calendar": ["calendar|*.ics", "event|meeting|reminder|appointment ... at|on|from ... AM|PM|Monday|Tuesday|Wednesday|Thursday|Friday"],
    "Video": ["video|*.mp4|*.mov|*.webm|recording ... summary|summarize|frame|transcript|said|moment|thumbnail|happens", "watch|transcribe|summarize|frame|transcript ... video|*.mp4|*.mov|*.webm|recording"],
    "Containers": ["docker|container"],
    "Notify": ["notify me|let me know when|tell me when|ping me|desktop notification"],
}  # fmt: skip
_PATTERNS = {name: [word_pattern(words) for words in each] for name, each in WHEN.items()}
# "15 3 * * 1-5": five fields, at least one of them a *.
_PATTERNS["Cron"].append(
    re.compile(r"(?<![\w*])(?=[^a-z\n]*\*)(?:[\d*/,-]{1,12} ){4}[\d*/,-]{1,12}(?![\w*])")
)


def asked_for(text: str, hidden: Collection[str]) -> list[str]:
    """The tools of `hidden` that `text`, a user's message, asks for, first mentioned first."""
    found = {}
    for name, patterns in _PATTERNS.items():
        starts = [match.start() for pattern in patterns if (match := pattern.search(text))]
        if name in hidden and starts:
            found[name] = min(starts)
    return sorted(found, key=lambda name: found[name])[:MOST]


def note(names: Collection[str]) -> str:
    listed = " and ".join(names)
    return f"{MARK}{listed}</tools_ready> You can call {listed} now; made for this kind of task."


def is_note(text: str) -> bool:
    return text.startswith(MARK)


def named_in(text: str) -> set[str]:
    """The tools a note says are ready."""
    found = re.match(rf"{MARK}(.*?)</tools_ready>", text)
    return set(found[1].split(" and ")) if found else set()
