"""The colours, from the web UI's themes (web/src/app/globals.css, which a test compares).

The web lays translucent panels over a page. A terminal cell has one background, so each
panel's colour is worked out over the page's. Everything drawn names what it is, such as
`class:diff.add`, and never a colour, so a theme changes at once with nothing drawn again.

Terminals with 256 colours get the nearest ones. With 16, the terminal's own colours and
background are used, and with none (NO_COLOR) only bold, underline and reverse: nothing on
the screen is told by colour alone.
"""

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import Style

NAMES = (
    "base", "glass", "raised", "edge", "ink", "ink_2", "accent", "accent_ink",
    "ok", "bad", "warn", "s1", "s2", "s3", "s4", "code",
)  # fmt: skip
AUTO = "auto"  # Paper or Graphite, whichever suits the terminal's own background


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    about: str
    dark: bool
    # As in the CSS: "#rrggbb", with "@" and its opacity when it has one.
    colours: dict[str, str] = field(hash=False)


def _colours(row: str) -> dict[str, str]:
    return dict(zip(NAMES, row.split(), strict=True))


THEMES = (
    Theme(
        "paper",
        "Paper",
        "Light and plain",
        False,
        _colours(
            "#ecece9 #ffffff@0.64 #ffffff@0.9 #000000@0.09 #1d1d1f #5a5a61 #0b63ce #ffffff "
            "#1d7a4c #b4470d #8a5a00 #1d1d1f #56677f #97a3b5 #cdd4de #000000@0.045"
        ),
    ),
    Theme(
        "chalk",
        "Chalk",
        "White, with ink for an accent",
        False,
        _colours(
            "#ffffff #f6f7f9@0.78 #ffffff@0.96 #0f172a@0.11 #16181d #565c69 #1f2430 #ffffff "
            "#17714a #b03d0a #855600 #16181d #4b5262 #9198a6 #d5d9e0 #0f172a@0.05"
        ),
    ),
    Theme(
        "lagoon",
        "Lagoon",
        "White, teal accent",
        False,
        _colours(
            "#ffffff #f6f7f9@0.78 #ffffff@0.96 #0f172a@0.11 #16181d #565c69 #0b6f6a #ffffff "
            "#17714a #b03d0a #855600 #16181d #3d6f73 #8fb3b3 #d2e3e2 #0f172a@0.05"
        ),
    ),
    Theme(
        "orchid",
        "Orchid",
        "White, violet accent",
        False,
        _colours(
            "#ffffff #f6f7f9@0.78 #ffffff@0.96 #0f172a@0.11 #16181d #565c69 #6d33d6 #ffffff "
            "#17714a #b03d0a #855600 #16181d #5f4f8f #a79bcb #dcd6ee #0f172a@0.05"
        ),
    ),
    Theme(
        "ember",
        "Ember",
        "White, burnt orange accent",
        False,
        _colours(
            "#ffffff #f6f7f9@0.78 #ffffff@0.96 #0f172a@0.11 #16181d #565c69 #b8400d #ffffff "
            "#17714a #b03d0a #855600 #16181d #855a45 #c5a593 #ecdcd2 #0f172a@0.05"
        ),
    ),
    Theme(
        "fern",
        "Fern",
        "White, green accent",
        False,
        _colours(
            "#ffffff #f6f7f9@0.78 #ffffff@0.96 #0f172a@0.11 #16181d #565c69 #17753c #ffffff "
            "#17714a #b03d0a #855600 #16181d #4c7059 #9cb9a5 #d6e6da #0f172a@0.05"
        ),
    ),
    Theme(
        "sand",
        "Sand",
        "Warm cream, terracotta accent",
        False,
        _colours(
            "#f3ecdf #fffcf5@0.66 #ffffff@0.9 #3c280a@0.12 #2a2118 #655949 #9c3f17 #ffffff "
            "#2c6b3f #a53a12 #7d5200 #2a2118 #7a6248 #b8a385 #ddd0b8 #3c280a@0.06"
        ),
    ),
    Theme(
        "mint",
        "Mint",
        "Pale green, deep green accent",
        False,
        _colours(
            "#e8f2ec #fafffc@0.66 #ffffff@0.9 #0a321e@0.12 #14261e #4b5f55 #0a6b49 #ffffff "
            "#12693f #a8400f #775300 #14261e #44705d #93b5a5 #cbded3 #0a321e@0.06"
        ),
    ),
    Theme(
        "lilac",
        "Lilac",
        "Pale violet, indigo accent",
        False,
        _colours(
            "#eeebf7 #fdfcff@0.66 #ffffff@0.9 #28145a@0.12 #1f1a33 #585270 #5536b8 #ffffff "
            "#1d6f48 #ab3f12 #7a5300 #1f1a33 #5d5488 #a49dc6 #d6d1e8 #28145a@0.06"
        ),
    ),
    Theme(
        "sky",
        "Sky",
        "Pale blue, navy accent",
        False,
        _colours(
            "#e6eff8 #fafdff@0.66 #ffffff@0.9 #0a285a@0.12 #12233a #4a5b70 #0a55b3 #ffffff "
            "#156b47 #a84010 #765200 #12233a #48668c #96b0cd #cddbea #0a285a@0.06"
        ),
    ),
    Theme(
        "blush",
        "Blush",
        "Pale rose, wine accent",
        False,
        _colours(
            "#f8ebed #fffcfc@0.66 #ffffff@0.9 #5a1428@0.12 #33161c #6b4f55 #a81f47 #ffffff "
            "#22694a #a03c0c #7a5100 #33161c #855663 #c7a1aa #e8d3d7 #5a1428@0.06"
        ),
    ),
    Theme(
        "citrus",
        "Citrus",
        "Pale lemon, olive accent",
        False,
        _colours(
            "#f6f4d8 #fffff6@0.66 #ffffff@0.9 #383806@0.12 #25260f #5b5c40 #5a6200 #ffffff "
            "#1f6b3d #a63c0f #7b5200 #25260f #6c6f3c #b3b57f #dedfb4 #383806@0.06"
        ),
    ),
    Theme(
        "graphite",
        "Graphite",
        "Dark and plain",
        True,
        _colours(
            "#19191b #2a2a2e@0.62 #404046@0.75 #ffffff@0.09 #f2f2f4 #a4a4ac #5e9eff #0a1628 "
            "#5ccb8e #f29b4c #e6c25a #f2f2f4 #a4a4ac #6c6c74 #46464c #ffffff@0.05"
        ),
    ),
    Theme(
        "slate",
        "Blue Slate",
        "Cool blue-grey glass",
        True,
        _colours(
            "#1a2432 #243246@0.58 #364862@0.72 #bed7ff@0.13 #e9eff7 #a3b4c9 #8ebbff #0e1a2a "
            "#7fd4b1 #f4a96c #ebcb7a #e9eff7 #8ebbff #46689a #395171 #c8dcff@0.06"
        ),
    ),
    Theme(
        "mustard",
        "Mustard Charcoal",
        "Warm charcoal, mustard accent",
        True,
        _colours(
            "#1b1a18 #2b2925@0.62 #423f39@0.75 #fff0d2@0.11 #f4efe6 #b6ae9f #e0ae3f #1b1a18 "
            "#a8d28c #e9825a #e8c468 #f4efe6 #e0ae3f #9a8558 #54493a #fff0d2@0.06"
        ),
    ),
    Theme(
        "midnight",
        "Midnight",
        "Near-black indigo, periwinkle accent",
        True,
        _colours(
            "#0d1020 #1c2038@0.62 #30365a@0.75 #c8cdff@0.12 #eceefb #a3a9c9 #a9adff #10132b "
            "#76d3a8 #f5a06e #e8c874 #eceefb #a9adff #565c9c #333a66 #c8cdff@0.06"
        ),
    ),
    Theme(
        "pine",
        "Pine",
        "Deep green, jade accent",
        True,
        _colours(
            "#101a15 #1f2e26@0.62 #34493e@0.75 #cdf0dc@0.12 #e9f3ed #a1b8ab #74d3a0 #0b1a12 "
            "#8fd68a #f0a06a #e4c76f #e9f3ed #74d3a0 #3f7459 #2f4a3c #cdf0dc@0.06"
        ),
    ),
    Theme(
        "plum",
        "Plum",
        "Dark aubergine, pink accent",
        True,
        _colours(
            "#1b1220 #30223a@0.62 #4c3858@0.75 #f3d6ff@0.12 #f5ecf7 #bca8c4 #f09ad0 #2a0f22 "
            "#8ad4a4 #f4a070 #e9c874 #f5ecf7 #f09ad0 #875a94 #55405f #f3d6ff@0.06"
        ),
    ),
    Theme(
        "espresso",
        "Espresso",
        "Dark roast brown, apricot accent",
        True,
        _colours(
            "#1d1512 #33261f@0.62 #503d34@0.75 #ffe2d2@0.12 #f6ede7 #c0aca0 #f2a27e #2b130a "
            "#a6d08c #f2917f #e8c06a #f6ede7 #f2a27e #8d604b #574237 #ffe2d2@0.06"
        ),
    ),
)
BY_ID = {theme.id: theme for theme in THEMES}


def find(choice: str, dark: bool) -> Theme:
    """The theme chosen, or for "auto" (and one that's gone), the plain one that suits."""
    return BY_ID.get(choice) or BY_ID["graphite" if dark else "paper"]


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def over(colour: str, page: str, opacity: float | None = None) -> str:
    """A translucent colour ("#rrggbb@0.5") as it looks laid over `page`."""
    name, _, own = colour.partition("@")
    alpha = opacity if opacity is not None else float(own or 1)
    mixed = (
        round(a * alpha + b * (1 - alpha)) for a, b in zip(_rgb(name), _rgb(page), strict=True)
    )
    return "#" + "".join(f"{part:02x}" for part in mixed)


@lru_cache(maxsize=64)
def style_for(theme: Theme, depth: ColorDepth) -> Style:
    if depth == ColorDepth.DEPTH_1_BIT:
        return Style.from_dict({**ATTRIBUTES, **PLAIN})
    if depth == ColorDepth.DEPTH_4_BIT:
        quiet = "ansigray" if theme.dark else "ansibrightblack"
        return Style.from_dict({**ATTRIBUTES, **SIXTEEN, "quiet": quiet, "md.quote": quiet})
    if depth == ColorDepth.DEPTH_8_BIT:
        tints = DARK_TINTS if theme.dark else LIGHT_TINTS
        return Style.from_dict({**ATTRIBUTES, **_rich_colours(theme), **tints})
    return Style.from_dict({**ATTRIBUTES, **_rich_colours(theme)})


def _rich_colours(theme: Theme) -> dict[str, str]:
    c = theme.colours
    base, ink, quiet, accent = c["base"], c["ink"], c["ink_2"], c["accent"]
    panel = over(c["glass"], base)
    soft = 0.13 if not theme.dark else 0.16
    tint = {
        name: (over(c[name], base, soft), over(c[name], base, 0.32 if not theme.dark else 0.4))
        for name in ("ok", "bad")
    }
    picked = over(accent, panel, 0.16 if not theme.dark else 0.2)
    code = over(c["code"], base)
    return {
        "page": f"bg:{base} {ink}",
        "dock": f"bg:{panel} {ink}",
        "edge": over(c["edge"], base, 0.2),
        "quiet": quiet,
        "faint": over(quiet, base, 0.62),
        "accent": accent,
        "ok": c["ok"],
        "bad": c["bad"],
        "warn": c["warn"],
        "prompt": f"bg:{panel}",
        "prompt.mark": accent,
        "picked": f"bg:{picked}",
        "chip": f"bg:{over(ink, panel, 0.09 if not theme.dark else 0.14)} {ink}",
        "chip.main": f"bg:{accent} {c['accent_ink']}",
        "code": f"bg:{code}",
        "md.code": f"bg:{over(c['code'], base, 0.075 if not theme.dark else 0.1)}",
        "md.link": accent,
        "md.quote": quiet,
        "diff.add": f"bg:{tint['ok'][0]}",
        "diff.del": f"bg:{tint['bad'][0]}",
        "diff.add.word": f"bg:{tint['ok'][1]}",
        "diff.del.word": f"bg:{tint['bad'][1]}",
        "diff.add.mark": c["ok"],
        "diff.del.mark": c["bad"],
        "found": f"bg:{over(c['warn'], base, 0.3)}",
        "found.now": f"bg:{c['warn']} {base}",
        "paste": f"bg:{picked} {accent}",
        "s1": c["s1"],
        "s2": c["s2"],
        "s3": c["s3"],
        "s4": c["s4"],
        "tok.keyword": accent,
        "tok.string": c["ok"],
        "tok.number": c["warn"],
        "tok.comment": f"{quiet} italic",
        "tok.name": f"{ink} bold",
    }


# What each thing keeps whatever the colours: its weight, and its shape.
ATTRIBUTES = {
    "strong": "bold",
    "md.strong": "bold",
    "md.em": "italic",
    "md.strike": "strike",
    "md.h": "bold",
    "md.h1": "bold underline",
    "md.link": "underline",
}
# With 256 colours a faint tint comes out grey, the same for what's added and what's removed,
# so these name the nearest that are still green and red.
DARK_TINTS = {
    "diff.add": "bg:#005f00",
    "diff.del": "bg:#5f0000",
    "diff.add.word": "bg:#008700",
    "diff.del.word": "bg:#870000",
    "diff.add.mark": "#ffffff",
    "diff.del.mark": "#ffffff",
}
LIGHT_TINTS = {
    "diff.add": "bg:#d7ffd7",
    "diff.del": "bg:#ffd7d7",
    "diff.add.word": "bg:#afffaf",
    "diff.del.word": "bg:#ffafaf",
}
SIXTEEN = {
    "page": "",
    "dock": "",
    "edge": "ansibrightblack",
    "quiet": "ansibrightblack",
    "faint": "ansibrightblack",
    "accent": "ansiblue",
    "ok": "ansigreen",
    "bad": "ansired",
    "warn": "ansiyellow",
    "prompt": "bold",
    "prompt.mark": "ansiblue bold",
    "picked": "reverse",
    # One colour across the row that's chosen, whatever its parts are elsewhere.
    "picked accent": "fg:default",
    "picked quiet": "fg:default",
    "chip": "bold",
    "chip.main": "reverse bold",
    "md.code": "ansicyan",
    "md.link": "ansiblue underline",
    "md.quote": "ansibrightblack",
    "diff.add": "ansigreen",
    "diff.del": "ansired",
    "diff.add.word": "reverse",
    "diff.del.word": "reverse",
    "found": "underline bold",
    "found.now": "reverse",
    "paste": "ansiblue",
    "s1": "",
    "s2": "ansiblue",
    "s3": "ansicyan",
    "s4": "ansibrightblack",
    "tok.keyword": "ansiblue",
    "tok.string": "ansigreen",
    "tok.number": "ansiyellow",
    "tok.comment": "ansibrightblack",
    "tok.name": "bold",
}
PLAIN = {
    "prompt": "bold",
    "prompt.mark": "bold",
    "picked": "reverse",
    "chip": "bold",
    "chip.main": "reverse bold",
    "md.code": "bold",
    "diff.add.word": "underline",
    "diff.del.word": "underline",
    "found": "underline bold",
    "found.now": "reverse",
    "tok.name": "bold",
}


class Choices:
    """What the person last chose here, kept in ~/.zwans/tui.json: config.toml is theirs, and
    Zwans never writes to it."""

    def __init__(self, home: Path) -> None:
        self.path = home / "tui.json"
        self.theme = AUTO
        self.pane = True  # the side pane, where there's room for it
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(saved, dict):
            self.theme = str(saved.get("theme") or AUTO)
            self.pane = saved.get("pane") is not False

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps({"theme": self.theme, "pane": self.pane})
            self.path.write_text(text + "\n", encoding="utf-8")
        except OSError:
            pass  # it still applies until Zwans is closed
