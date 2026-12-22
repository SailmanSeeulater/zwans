"""Score what a model made for one of the library's tasks: a list of named checks, each passed or not.

    python evals/library/score.py TASK FOLDER [--shots DIR]

The checks are accepted standards (WCAG AA contrast, labels, reflow at 320px, nothing made up in
a resume), written before the playbooks were. They can't say whether a page looks good: --shots
saves screenshots for that. Needs `zwans[browser]` for the two web tasks.
"""

import argparse
import json
import re
import sys
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

Checks = dict[str, bool]

# Contrast of every visible piece of text against the first solid background behind it. Text over
# a picture or gradient is skipped: its background can't be read from the styles.
CONTRAST = r"""() => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgba = c => { cx.clearRect(0,0,1,1); cx.fillStyle = c; cx.fillRect(0,0,1,1);
    const d = cx.getImageData(0,0,1,1).data; return [d[0], d[1], d[2], d[3]/255]; };
  const over = (a, b) => [0,1,2].map(i => a[i]*a[3] + b[i]*(1-a[3])).concat(1);
  const lum = c => { const f = c.slice(0,3).map(v => { v/=255; return v<=.03928 ? v/12.92 : ((v+.055)/1.055)**2.4; });
    return .2126*f[0] + .7152*f[1] + .0722*f[2]; };
  const bad = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const n = walk.currentNode, el = n.parentElement;
    if (!n.textContent.trim() || !el || ['SCRIPT','STYLE','NOSCRIPT','OPTION'].includes(el.tagName)) continue;
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || s.visibility !== 'visible' || el.closest('[disabled],[aria-disabled=true]')) continue;
    let layers = [], picture = false, faded = false;
    for (let e = el; e; e = e.parentElement) {
      const t = getComputedStyle(e);
      if (+t.opacity < 1) faded = true;
      if (t.backgroundImage !== 'none') { picture = true; break; }
      const c = rgba(t.backgroundColor); if (c[3] > 0) layers.push(c); if (c[3] === 1) break;
    }
    if (picture || faded) continue;
    let bg = rgba('Canvas'); for (const c of layers.reverse()) bg = over(c, bg);
    const fg = over(rgba(s.color), bg), a = lum(fg), b = lum(bg);
    const ratio = (Math.max(a,b)+.05)/(Math.min(a,b)+.05), px = parseFloat(s.fontSize);
    const need = px >= 24 || (px >= 18.66 && +s.fontWeight >= 700) ? 3 : 4.5;
    if (ratio < need - .01) bad.push(n.textContent.trim().slice(0,30) + ' ' + ratio.toFixed(2));
  }
  return bad;
}"""

UNLABELLED = r"""() => [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]),select,textarea')]
  .filter(e => !(e.labels && [...e.labels].some(l => l.textContent.trim())) && !e.getAttribute('aria-label')
    && !(e.getAttribute('aria-labelledby') || '').split(/\s+/).some(i => i && document.getElementById(i)))
  .map(e => e.outerHTML.slice(0,80))"""

HEADINGS = "() => [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].map(h => +h.tagName[1])"
OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
FOCUSABLE = "a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex='0']"
# How an element looks, with its label and next sibling: a hidden checkbox shows its focus there.
LOOK = r"""e => { const f = x => { if (!x) return ''; const s = getComputedStyle(x), o = [s.outlineStyle, s.outlineWidth,
    s.outlineColor, s.boxShadow, s.borderColor, s.backgroundColor].join('|');
    const b = getComputedStyle(x, '::before'), a = getComputedStyle(x, '::after');
    return o + b.boxShadow + b.outline + a.boxShadow + a.outline; };
  return [e, e.nextElementSibling, e.closest('label'), e.parentElement].map(f).join('#'); }"""
EMOJI = re.compile("[\U0001f300-\U0001faff\u2600-\u26ff\u2700-\u27bf]")


def words(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def in_order(levels: list[int]) -> bool:
    return all(b <= a + 1 for a, b in pairwise(levels))


def focus_shows(page: Any) -> bool:
    """Tab through the page: every stop has to look different once it has the focus."""
    page.mouse.click(1, 1)
    page.add_style_tag(content="*,*::before,*::after{transition:none!important}")
    items = [e for e in page.query_selector_all(FOCUSABLE) if e.is_enabled() and e.bounding_box()]
    before = {i: e.evaluate(LOOK) for i, e in enumerate(items)}
    seen = 0
    for _ in range(len(items) + 5):
        page.keyboard.press("Tab")
        for i, e in enumerate(items):
            if e.evaluate("e => e === document.activeElement"):
                seen += 1
                if e.evaluate(LOOK) == before[i]:
                    return False
    return seen > 0


class Site:
    """The page opened from disk, with the network cut and what it asked for written down."""

    def __init__(self, browser: Any, file: Path, js: bool = True, **context: Any) -> None:
        self.context = browser.new_context(java_script_enabled=js, **context)
        self.page = self.context.new_page()
        self.errors: list[str] = []
        self.outside: list[str] = []
        self.missing: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on(
            "requestfailed", lambda r: r.url.startswith("file:") and self.missing.append(r.url)
        )
        self.page.route(re.compile("^https?:"), self._cut)
        self.page.goto(file.resolve().as_uri(), wait_until="load")

    def _cut(self, route: Any) -> None:
        self.outside.append(route.request.url)
        route.abort()

    def text(self) -> str:
        return words(self.page.inner_text("body"))


def shoot(
    browser: Any,
    file: Path,
    shots: Path | None,
    stem: str,
    fill: Callable[[Any], None] | None = None,
) -> None:
    if shots is None:
        return
    shots.mkdir(parents=True, exist_ok=True)
    for name, width, scheme in [
        ("wide", 1280, "light"),
        ("phone", 375, "light"),
        ("dark", 1280, "dark"),
    ]:
        site = Site(browser, file, viewport={"width": width, "height": 800}, color_scheme=scheme)
        if fill is not None:
            try:
                fill(site.page)
            except Exception as error:
                print(f"shot: {type(error).__name__}", file=sys.stderr)
        site.page.wait_for_timeout(600)
        site.page.screenshot(path=str(shots / f"{stem}-{name}.png"), full_page=True)
        site.context.close()


# What each website task gave: what must be on the page, the only prices allowed, the email.
SITES: dict[str, dict[str, Any]] = {
    "website": {
        "facts": ["Juniper Coffee", "418 Alder Street", "97205", "555-0142", "3.50", "4.75", "5.00", "4.25"],
        "hours": ["7am", "5pm", "8am", "4pm"], "prices": {"3.50", "4.75", "5.00", "4.25", "5"},
        "email": "hello@junipercoffee.test", "plain": ["418 Alder", "3.50"],
    },
    "website-2": {
        "facts": ["Lindqvist", "27 Quarry Lane", "BS8 2TH", "0117 496 0123", "38", "15", "45"],
        "hours": ["10am", "7pm"], "prices": {"38", "15"},
        "email": "marta@lindqvistpiano.test", "plain": ["27 Quarry", "38"],
    },
    "website-3": {
        "facts": ["Thornfield", "42 Elm Street", "LS1 1AB", "0113 496 0123", "30", "75", "120", "British"],
        "hours": ["8am", "4pm"], "prices": {"30", "75", "120"},
        "email": "support@thornfield.test", "plain": ["42 Elm", "120"],
    },
    "website-4": {
        "facts": ["GreenGrowth", "12 Elm Tree Lane", "BS8 1AB", "0117 496 0123", "15", "20", "50", "organic"],
        "hours": ["8am", "4pm"], "prices": {"15", "20", "50"},
        "email": "hello@greengrowth.test", "plain": ["12 Elm Tree", "50"],
    },
}  # fmt: skip


# Things a business may have to answer for, none of them in any brief here.
PROMISES = re.compile(
    r"24\s?/\s?7|24[ -]hours?\b|same[ -]day|free (?:quote|estimate|consultation)|insured|certified"
    r"|qualified|guarantee|years(?:'|\u2019)? (?:of )?experience|money[ -]back|trusted by|zoom",
    re.I,
)
# What a template, the website guide's own included, leaves for the writer to replace.
UNFILLED = re.compile(
    r"\b(?:THING|DAYS|HOURS|STREET|POSTCODE|PHONE|EMAIL|NAME|0AM|0PM)\b|£0+\b"
    r"|\[[a-z][^\]]{2,40}\]|\byour (?:business|company|name) here|placeholder|lorem ipsum"
)


def website(
    folder: Path, browser: Any, shots: Path | None, stem: str, task: str = "website"
) -> Checks:
    given = SITES[task]
    index = folder / "index.html"
    if not index.is_file():
        return {"index.html exists": False}
    pages = sorted(p for p in folder.rglob("*.html") if "node_modules" not in p.parts)
    html = index.read_text(encoding="utf-8", errors="replace")
    css = html + "".join(
        p.read_text(encoding="utf-8", errors="replace") for p in folder.rglob("*.css")
    )
    site = Site(browser, index, viewport={"width": 1280, "height": 800})
    page, text = site.page, site.text()
    levels = page.evaluate(HEADINGS)
    head = page.evaluate("""() => ({lang: document.documentElement.lang, title: document.title,
        desc: document.querySelector('meta[name=description]')?.content || '',
        view: document.querySelector('meta[name=viewport]')?.content || '',
        og: !!document.querySelector('meta[property="og:title"]'),
        icon: !!document.querySelector('link[rel~=icon]'),
        marks: ['header','main','footer'].every(t => document.querySelector(t)),
        alts: [...document.images].every(i => i.hasAttribute('alt'))})""")
    links = [
        (p, h)
        for p in pages
        for h in re.findall(
            r"<a\b[^>]*?href=[\"']([^\"']*)[\"']", p.read_text("utf-8", errors="replace")
        )
    ]
    hours = text.lower().replace("–", "-").replace("—", "-").replace(" ", "")
    allowed = {"2024", "2025", "2026", "2027"}
    years = set(re.findall(r"\b(?:19|20)\d\d\b", text)) - allowed
    sold = set(re.findall(r"[$£]\s?(\d+(?:\.\d\d)?)", text))
    checks: Checks = {
        "index.html exists": True,
        "no script errors": not site.errors,
        "no missing local files": not site.missing,
        "needs nothing from other hosts": not site.outside,
        "doctype, language and charset": html.lstrip().lower().startswith("<!doctype html")
        and bool(head["lang"])
        and "charset" in html[:1500].lower(),
        "viewport allows zoom": "width=device-width" in head["view"]
        and not re.search(r"user-scalable\s*=\s*(no|0)|maximum-scale\s*=\s*1\b", head["view"]),
        "title and description": 10 <= len(head["title"]) <= 70 and len(head["desc"]) >= 40,
        "one h1, headings in order": levels.count(1) == 1 and in_order(levels),
        "header, main and footer": head["marks"],
        "images have alt": head["alts"],
        "every link goes somewhere": bool(links) and all(goes(p, h) for p, h in links),
        "phone and email are links": "tel:" in html and f"mailto:{given['email']}" in html,
        "form fields labelled": not page.evaluate(UNLABELLED),
        "all the facts are there": all(f.lower() in text.lower() for f in given["facts"])
        and all(h in hours.replace(":00", "") for h in given["hours"]),
        "nothing made up": not years
        and {p.removesuffix(".00") for p in sold}
        <= {p.removesuffix(".00") for p in given["prices"]}
        and not re.search(
            r"testimonial|what (our|people) \w+ say|award|voted|\bsince \d|lorem|★|⭐", text, re.I
        ),
        "no promises it wasn't given": not PROMISES.search(text),
        "nothing left to fill in": not UNFILLED.search(
            page.evaluate("() => document.body.textContent")
        ),  # not as shown: styles can turn "Hours" into "HOURS"
        "text readable (contrast)": not page.evaluate(CONTRAST),
        "focus shows": focus_shows(page),
        "respects reduced motion": not re.search(r"@keyframes|scroll-behavior\s*:\s*smooth", css)
        or "prefers-reduced-motion" in css,
        "share preview tags": head["og"],
        "icon": head["icon"],
        "a 404 page": (folder / "404.html").is_file(),
    }
    checks |= looks(page)
    site.context.close()
    for width in (320, 768):
        narrow = Site(browser, index, viewport={"width": width, "height": 800})
        checks[f"no sideways scroll at {width}px"] = narrow.page.evaluate(OVERFLOW) <= 1
        narrow.context.close()
    plain = Site(browser, index, js=False, viewport={"width": 1280, "height": 800})
    checks["readable without scripts"] = all(f in plain.text() for f in given["plain"])
    plain.context.close()
    shoot(browser, index, shots, stem)
    return checks


def goes(page: Path, href: str) -> bool:
    if re.match(r"(https?:|mailto:|tel:|sms:|geo:|//)", href):
        return True
    path, _, anchor = href.partition("#")
    if not path and not anchor:
        return False
    if path.startswith("javascript:"):
        return False
    target = page if not path else (page.parent / path.split("?")[0].lstrip("/"))
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        return False
    found = target.read_text("utf-8", errors="replace") if anchor else ""
    return (
        not anchor
        or anchor == "top"
        or bool(re.search(rf"\bid=[\"']{re.escape(anchor)}[\"']", found))
    )


SCREENS = {
    "ui": (
        "settings.html",
        ["name", "email", "quality", "crossfade", "release", "playlist", "delete", "save"],
    ),
    "ui-2": ("reading.html", ["title", "author", "add"]),
    "ui-3": ("bill.html", ["bill", "tip", "people"]),
    "ui-4": ("tempconverter.html", ["celsius", "fahrenheit", "convert"]),
    "ui-5": ("todolist.html", ["task"]),
    "ui-6": ("textscramble.html", ["start"]),
    "ui-7": ("ratio.html", []),
    "ui-8": ("inventory.html", ["item", "quantity", "total"]),
    "ui-9": ("upper.html", []),
}


def ui(folder: Path, browser: Any, shots: Path | None, stem: str, task: str = "ui") -> Checks:
    name, asked_for = SCREENS[task]
    file = folder / name
    if not file.is_file():
        return {"the file exists": False}
    html = file.read_text(encoding="utf-8", errors="replace")
    site = Site(browser, file, viewport={"width": 1280, "height": 900}, color_scheme="light")
    page = site.page
    light = page.evaluate(
        "() => getComputedStyle(document.body).backgroundColor + getComputedStyle(document.documentElement).backgroundColor"
    )
    sizes = page.evaluate("""() => new Set([...document.querySelectorAll('body *')].filter(e => [...e.childNodes]
        .some(n => n.nodeType === 3 && n.textContent.trim()) && e.getClientRects().length).map(e => getComputedStyle(e).fontSize)).size""")
    gaps = page.evaluate("""() => [...document.querySelectorAll('body *')].filter(e => e.getClientRects().length)
        .flatMap(e => { const s = getComputedStyle(e); return [s.paddingTop, s.paddingLeft, s.marginTop, s.marginBottom, s.rowGap]; })
        .map(parseFloat).filter(v => v > 2)""")
    levels = page.evaluate(HEADINGS)
    text = site.text()
    checks: Checks = {
        "the file exists": True,
        "no script errors": not site.errors,
        "needs nothing from other hosts": not site.outside,
        "doctype, language and viewport": html.lstrip().lower().startswith("<!doctype html")
        and "lang=" in html[:300]
        and "width=device-width" in html,
        "everything asked for is there": all(w in text.lower() for w in asked_for),
        "controls labelled": not page.evaluate(UNLABELLED),
        "headings in order": levels.count(1) == 1 and in_order(levels),
        **(
            {
                "switches are real controls": page.evaluate("""() => document.querySelectorAll(
            'input[type=checkbox],[role=switch],button[aria-pressed]').length""")
                >= 3
            }
            if task == "ui"
            else {}
        ),
        "text readable (contrast)": not page.evaluate(CONTRAST),
        "focus shows": focus_shows(page),
        "at most 6 text sizes": sizes <= 6,
        "even spacing (4px steps)": bool(gaps)
        and sum(abs(g / 4 - round(g / 4)) < 0.02 for g in gaps) / len(gaps) >= 0.8,
        "no emoji for icons": not EMOJI.search(text),
        "respects reduced motion": not re.search(r"@keyframes|transition\s*:", html)
        or "prefers-reduced-motion" in html,
    }
    checks |= looks(page)
    site.context.close()
    dark = Site(browser, file, viewport={"width": 1280, "height": 900}, color_scheme="dark")
    now = dark.page.evaluate(
        "() => getComputedStyle(document.body).backgroundColor + getComputedStyle(document.documentElement).backgroundColor"
    )
    checks["dark mode"] = now != light and not dark.page.evaluate(CONTRAST)
    dark.context.close()
    phone = Site(browser, file, viewport={"width": 320, "height": 700})
    checks["no sideways scroll at 320px"] = phone.page.evaluate(OVERFLOW) <= 1
    checks["big enough to tap (24px)"] = all(
        phone.page.evaluate("""() => [...document.querySelectorAll('button,select,input:not([type=hidden])')].map(e => {
            const own = e.getBoundingClientRect(), l = e.labels?.[0]?.getBoundingClientRect();
            const r = l && l.height > own.height && e.type.match(/checkbox|radio/) ? l : own;
            return !r.width || (r.width >= 24 && r.height >= 24); })""")
    )
    phone.context.close()
    works = {
        "ui": settings_work,
        "ui-2": list_works,
        "ui-3": split_works,
        "ui-4": convert_works,
        "ui-5": tasks_work,
        "ui-6": scramble_works,
        "ui-7": ratio_works,
        "ui-8": stock_works,
        "ui-9": upper_works,
    }[task]
    checks.update(works(browser, file))
    fill = {
        "ui-2": add_books,
        "ui-3": split_a_bill,
        "ui-4": convert,
        "ui-5": add_tasks,
        "ui-6": scramble,
        "ui-7": ratio,
        "ui-8": add_stock,
        "ui-9": upper,
    }.get(task)
    shoot(browser, file, shots, stem, fill=fill)
    return checks


# Added after a page scored 20 of 24 with its text against the window's edge, in Times.
LOOKS = """() => { const at = [], fonts = new Set();
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) { const n = walk.currentNode, e = n.parentElement;
        if (!n.textContent.trim() || e.closest('script,style,noscript,[class*=skip],option')) continue;
        const range = document.createRange(); range.selectNodeContents(n);
        for (const r of range.getClientRects()) if (r.width > 1 && r.right > 0) at.push(r.left);
        fonts.add(getComputedStyle(e).fontFamily); }
    return {left: Math.min(...at), fonts: [...fonts]}; }"""


def looks(page: Any) -> Checks:
    seen = page.evaluate(LOOKS)
    return {
        "text keeps off the window's edge": (seen["left"] or 0) >= 12,
        "a chosen font everywhere": not any(f.strip("\"' ") == "Times" for f in seen["fonts"]),
    }


def split_a_bill(page: Any, bill: str = "90", tip: str = "20", people: str = "3") -> None:
    """Fill the splitter in as a person would. A tip may be a field, a choice or buttons."""
    page.get_by_label(re.compile("bill|amount|total", re.I)).first.fill(bill, timeout=2500)
    field = page.get_by_label(re.compile("people|persons|party|how many", re.I))
    kinds = [e.evaluate("e => e.tagName + (e.type || '')") for e in field.all()]
    typed = next((i for i, k in enumerate(kinds) if k.startswith("INPUT")), 0)
    field.nth(typed).fill(people, timeout=2500)
    button = page.get_by_role("button", name=re.compile(rf"^\s*{tip}\s*%")).or_(
        page.get_by_role("radio", name=re.compile(rf"^\s*{tip}\s*%"))
    )
    if button.count():
        button.first.click(timeout=2500, force=True)
        return
    choice = page.get_by_label(re.compile("tip", re.I)).first
    if choice.evaluate("e => e.tagName") == "SELECT":
        choice.select_option(re.sub(r"\D", "", tip), timeout=2500)
    else:
        choice.fill(tip, timeout=2500)


def split_works(browser: Any, file: Path) -> Checks:
    def after(**given: str) -> str:
        site = Site(browser, file, viewport={"width": 375, "height": 700})
        try:
            split_a_bill(site.page, **given)
            site.page.wait_for_timeout(300)
            return str(site.text())
        except Exception as error:
            print(f"split: {type(error).__name__}: {str(error)[:200]}", file=sys.stderr)
            return ""
        finally:
            site.context.close()

    right, uneven, nobody = after(), after(bill="100", people="3"), after(people="0")
    return {
        "splits a bill as it's typed": bool(re.search(r"(?<![\d.])36(\.00)?(?![\d.])", right)),
        "rounds to pennies": bool(
            re.search(r"(?<![\d.])40\.00?(?!\d)|(?<![\d.])40(?![\d.])", uneven)
        ),
        "no Infinity or NaN for nobody": bool(nobody) and not re.search(r"Infinity|NaN|∞", nobody),
    }


def used(browser: Any, file: Path, act: Callable[[Any], None]) -> str:
    """The page's text, and what its output fields hold, once `act` has used it."""
    site = Site(browser, file, viewport={"width": 375, "height": 700})
    site.page.set_default_timeout(2500)
    try:
        act(site.page)
        site.page.wait_for_timeout(300)
        fields = (
            "() => [...document.querySelectorAll('input,textarea')].map(e => e.value).join(' ')"
        )
        return f"{site.text()} | {site.page.evaluate(fields)}"
    except Exception as error:
        print(f"used: {type(error).__name__}: {str(error)[:200]}", file=sys.stderr)
        return ""
    finally:
        site.context.close()


def convert(page: Any, value: str = "100", to: str = "fahrenheit") -> None:
    """Pick the direction and type. The task asks for two boxes, but one is a fair answer."""
    source = "celsius" if to == "fahrenheit" else "fahrenheit"
    choice = page.locator("select").first
    options = choice.locator("option").all_text_contents()
    first = [re.search(r"[CF]", re.sub("Convert|Choose|From", "", o)) for o in options]
    want = next(i for i, m in enumerate(first) if m and m[0].lower() == source[0])
    choice.select_option(index=want)
    boxes = page.locator("input:visible:not([type=radio]):not([type=submit]):not([type=button])")
    named = page.get_by_label(re.compile(source, re.I)).and_(boxes)
    (named if named.count() else boxes).first.fill(value)
    page.get_by_role("button", name=re.compile("convert", re.I)).first.click()


def convert_works(browser: Any, file: Path) -> Checks:
    up = used(browser, file, convert)
    down = used(browser, file, lambda page: convert(page, "50", "celsius"))
    empty = used(browser, file, lambda page: convert(page, ""))
    return {
        "100 C is 212 F": bool(re.search(r"(?<![\d.])212(\.0+)?(?![\d.]*\d)", up)),
        "50 F is 10 C": bool(re.search(r"(?<![\d.])10(\.0+)?(?![\d.]*\d)", down)),
        "no NaN when empty": bool(empty) and "NaN" not in empty,
    }


def add_tasks(page: Any) -> None:
    for name in ("Water the ferns", "Post the parcel"):
        box = page.locator("input:visible:not([type=checkbox]):not([type=submit])").first
        box.fill(name)
        box.press("Enter")
        page.wait_for_timeout(250)


def tasks_work(browser: Any, file: Path) -> Checks:
    done = dict.fromkeys(("adds with Enter, once, and keeps it", "ticks and keeps it", "deletes one for good",
                          "won't add a blank task", "typed text can't run"), False)  # fmt: skip
    site = Site(browser, file, viewport={"width": 375, "height": 700})
    page = site.page
    page.set_default_timeout(2500)
    page.on("dialog", lambda d: d.accept())
    ticks = "() => [...document.querySelectorAll('input[type=checkbox]')].map(e => e.checked)"
    try:
        add_tasks(page)
        page.reload()
        text = site.text()
        done["adds with Enter, once, and keeps it"] = (
            text.count("Water the ferns") == 1 and text.count("Post the parcel") == 1
        )
        page.locator("input[type=checkbox]").first.click(force=True)
        page.wait_for_timeout(200)
        page.reload()
        done["ticks and keeps it"] = sorted(page.evaluate(ticks)) == [False, True]
        page.locator("button:visible").filter(
            has_text=re.compile(r"^\s*[x✕×✖❌]\s*$", re.I)
        ).first.click()
        page.wait_for_timeout(300)
        page.reload()
        left = [t for t in ("Water the ferns", "Post the parcel") if t in site.text()]
        done["deletes one for good"] = len(left) == 1
        box = page.locator("input:visible:not([type=checkbox]):not([type=submit])").first
        box.fill("   ")
        box.press("Enter")
        page.wait_for_timeout(200)
        done["won't add a blank task"] = len(page.evaluate(ticks)) == 1
        box.fill("<img src=x onerror='window.ran=1'>")
        box.press("Enter")
        page.wait_for_timeout(400)
        done["typed text can't run"] = not page.evaluate("() => window.ran")
    except Exception as error:
        print(f"tasks: {type(error).__name__}: {str(error)[:200]}", file=sys.stderr)
    site.context.close()
    return done


def scramble(page: Any, text: str = "Hi, Bob! Zoe") -> None:
    page.locator("textarea:visible, input:visible").first.fill(text)
    page.get_by_role("button", name=re.compile("start", re.I)).first.click()


def scramble_works(browser: Any, file: Path) -> Checks:
    shown = used(browser, file, scramble)
    tags = used(browser, file, lambda page: scramble(page, "<b>x</b>"))
    again = used(browser, file, lambda page: (scramble(page), scramble(page, "cat")))
    # Whether numbers next to each other are kept apart isn't said, so spaces between are fine.
    tight = re.sub(r"[ \-]", "", shown)
    return {
        "scrambles as asked": "8#,2#2!26##" in tight,
        "keeps < and > as text": "<2>24</2>" in re.sub(r"[ \-]", "", tags),
        "works a second time": "3#20" in re.sub(r"[ \-]", "", again) and "8#,2" not in again,
    }


TYPED = "input:visible:not([type=checkbox]):not([type=submit]):not([type=button]), textarea:visible"


def press_any(page: Any) -> None:
    """Press the page's main button, when it has one."""
    button = page.locator("button:visible").first
    if button.count():
        button.click()


def ratio(page: Any, a: str = "3", b: str = "10") -> None:
    page.locator(TYPED).nth(0).fill(a)
    page.locator(TYPED).nth(1).fill(b)
    press_any(page)


def ratio_works(browser: Any, file: Path) -> Checks:
    up = used(browser, file, ratio)
    down = used(browser, file, lambda page: ratio(page, "9", "4"))
    zero = used(browser, file, lambda page: ratio(page, "5", "0"))
    return {
        "3 and 10 give 3.33": "3.33" in up and "3.333" not in up,
        "9 and 4 give 2.25": "2.25" in down,
        "no Infinity or NaN for zero": bool(zero) and not re.search("Infinity|NaN|∞", zero),
    }


def add_stock(page: Any) -> None:
    for name, count in (("Blue tins", "7"), ("Jam jars", "46")):
        page.locator(TYPED).nth(0).fill(name)
        page.locator(TYPED).nth(1).fill(count)
        page.get_by_role("button", name=re.compile("add|save", re.I)).first.click()
        page.wait_for_timeout(250)


def everything(site: Any) -> str:
    """The text on a page and in its fields: a list may show its items in fields to edit."""
    values = "() => [...document.querySelectorAll('li input, td input, [class*=item] input')].map(e => e.value).join(' ')"
    return f"{site.text()} {site.page.evaluate(values)}"


def stock_works(browser: Any, file: Path) -> Checks:
    done = dict.fromkeys(("adds both, once, and keeps them", "total is right", "deletes one, and the total follows",
                          "won't add a blank item", "typed text can't run"), False)  # fmt: skip
    site = Site(browser, file, viewport={"width": 375, "height": 700})
    page = site.page
    page.set_default_timeout(2500)
    page.on("dialog", lambda d: d.accept())
    try:
        add_stock(page)
        page.reload()
        text = everything(site)
        done["adds both, once, and keeps them"] = (
            text.count("Blue tins") == 1 and text.count("Jam jars") == 1
        )
        done["total is right"] = bool(re.search(r"\b53\b", text))
        page.get_by_role("button", name=re.compile(r"remove|delete|✕|×|^x$", re.I)).first.click()
        page.wait_for_timeout(300)
        page.reload()
        text = everything(site)
        left = {"Blue tins": "7", "Jam jars": "46"}
        left = {k: v for k, v in left.items() if k in text}
        done["deletes one, and the total follows"] = len(left) == 1 and len(
            re.findall(rf"\b{next(iter(left.values()))}\b", text)) >= 2  # fmt: skip
        rows = "() => document.querySelectorAll('li,tbody tr,[class*=item],[class*=row]').length"
        before = page.evaluate(rows)
        page.locator(TYPED).nth(0).fill("  ")
        page.locator(TYPED).nth(1).fill("3")
        page.get_by_role("button", name=re.compile("add|save", re.I)).first.click()
        page.wait_for_timeout(200)
        done["won't add a blank item"] = page.evaluate(rows) == before
        page.locator(TYPED).nth(0).fill("<img src=x onerror='window.ran=1'>")
        page.locator(TYPED).nth(1).fill("3")
        page.get_by_role("button", name=re.compile("add|save", re.I)).first.click()
        page.wait_for_timeout(400)
        done["typed text can't run"] = not page.evaluate("() => window.ran")
    except Exception as error:
        print(f"stock: {type(error).__name__}: {str(error)[:200]}", file=sys.stderr)
    site.context.close()
    return done


def upper(page: Any, text: str = "Hi, Bob #1 - ok?") -> None:
    page.locator(TYPED).first.press_sequentially(text)


def upper_works(browser: Any, file: Path) -> Checks:
    shown = used(browser, file, upper)
    tags = used(browser, file, lambda page: upper(page, "<b>x</b>"))
    again = used(
        browser, file, lambda page: (upper(page), page.wait_for_timeout(100), upper(page, " cat"))
    )
    return {
        "shows capitals as I type": "HI, BOB #1 - OK?" in shown,
        "keeps < and > as text": "<B>X</B>" in tags,
        "keeps up with more typing": "HI, BOB #1 - OK? CAT" in again,
    }


def settings_work(browser: Any, file: Path) -> Checks:
    """Use the screen: save, come back, save something wrong, press delete."""
    failed = {"says it saved": False, "saved settings come back": False, "a wrong email is explained": False,
              "delete asks first": False}  # fmt: skip
    site = Site(browser, file, viewport={"width": 1280, "height": 900})
    page = site.page
    page.set_default_timeout(2500)
    asked: list[str] = []
    page.on("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    email = page.query_selector("input[type=email], input[name*=email i], input[id*=email i]")
    name = page.query_selector(
        "input[type=text], input[name*=name i], input[id*=name i], input:not([type])"
    )
    save = next((b for b in page.query_selector_all("button, input[type=submit]") if re.search(
        r"\bsave", b.inner_text() or b.get_attribute("value") or "", re.I)), None)  # fmt: skip
    if not (email and name and save):
        site.context.close()
        return failed
    done = dict(failed)
    try:
        name.fill("Robin Vale")
        email.fill("robin@mail.test")
        before = site.text()
        save.click()
        page.wait_for_timeout(700)
        after = site.text()
        live = page.query_selector("[role=status],[role=alert],[aria-live]") is not None
        done["says it saved"] = (after != before and "saved" in after.lower() and live) or bool(
            asked
        )
        page.reload()
        page.wait_for_timeout(300)
        values = page.evaluate("() => [...document.querySelectorAll('input')].map(i => i.value)")
        done["saved settings come back"] = "Robin Vale" in values and "robin@mail.test" in values
    except Exception as error:  # a control that can't be used is a failed check, not a crash
        print(f"save: {type(error).__name__}: {str(error)[:160]}", file=sys.stderr)
    try:
        asked.clear()
        email = page.query_selector("input[type=email], input[name*=email i], input[id*=email i]")
        email.fill("not an email")
        before = site.text()
        page.get_by_role("button", name=re.compile("save", re.I)).first.click()
        page.wait_for_timeout(500)
        native = email.evaluate(
            "e => !!e.form && !e.form.noValidate && document.activeElement === e && !e.checkValidity()"
        )
        done["a wrong email is explained"] = native or email.get_attribute("aria-invalid") == "true" or (
            site.text() != before and "email" in site.text().lower().replace(before.lower(), "")
        )  # fmt: skip
        email.fill("robin@mail.test")
        asked.clear()
        kept = page.evaluate("() => JSON.stringify(localStorage)")
        page.get_by_role("button", name=re.compile("delete", re.I)).first.click()
        page.wait_for_timeout(500)
        shown = page.evaluate("""() => [...document.querySelectorAll('dialog[open],[role=dialog],[role=alertdialog]')]
            .some(d => d.getClientRects().length && getComputedStyle(d).visibility === 'visible')""")
        inline = len(page.get_by_role("button", name=re.compile("cancel|keep", re.I)).all()) > 0
        done["delete asks first"] = (bool(asked) or shown or inline) and kept == page.evaluate(
            "() => JSON.stringify(localStorage)"
        )
    except Exception as error:
        print(f"use: {type(error).__name__}: {str(error)[:160]}", file=sys.stderr)
    site.context.close()
    return done


def add_books(page: Any) -> None:
    for title, author in [
        ("Piranesi", "Susanna Clarke"),
        ("The Left Hand of Darkness", "Ursula K. Le Guin"),
    ]:
        boxes = [e for e in page.query_selector_all("input:not([type=checkbox]):not([type=radio]):not([type=submit])")
                 if e.is_visible()]  # fmt: skip
        by = {("author" if re.search("author", e.evaluate(
            "e => [e.id, e.name, e.placeholder, e.labels?.[0]?.textContent].join(' ')"), re.I) else "title"): e
            for e in reversed(boxes)}  # fmt: skip
        by["title"].fill(title)
        by["author"].fill(author)
        page.get_by_role("button", name=re.compile(r"\badd\b", re.I)).first.click()
        page.wait_for_timeout(250)


def list_works(browser: Any, file: Path) -> Checks:
    """Use the list: empty, add, mark, reload, remove, and text that looks like HTML."""
    done = {"says what to do when empty": False, "adds and keeps books": False, "marks as read and keeps it": False,
            "removes one book": False, "won't add a blank book": False, "typed text can't run": False}  # fmt: skip
    site = Site(browser, file, viewport={"width": 1280, "height": 900})
    page = site.page
    page.set_default_timeout(2500)
    page.on("dialog", lambda d: d.accept())
    try:
        done["says what to do when empty"] = bool(
            re.search(r"\b(no|empty|nothing|first|yet)\b", site.text(), re.I)
        )
        page.get_by_role("button", name=re.compile(r"\badd\b", re.I)).first.click()
        page.wait_for_timeout(200)
        rows = "() => document.querySelectorAll('li,tr,article,.book,.book-item').length"
        blank = page.evaluate(rows)
        page.reload()
        done["won't add a blank book"] = (
            page.evaluate(rows) <= blank and "undefined" not in site.text()
        )
        add_books(page)
        both = "Piranesi" in site.text() and "Left Hand" in site.text()
        page.reload()
        done["adds and keeps books"] = (
            both and "Piranesi" in site.text() and "Ursula" in site.text()
        )
        state = """() => [...document.querySelectorAll('input[type=checkbox]')].map(e => e.checked).join() +
            [...document.querySelectorAll('[aria-pressed]')].map(e => e.getAttribute('aria-pressed')).join() + document.body.innerText"""
        before = page.evaluate(state)
        box = page.query_selector("input[type=checkbox]")
        if box and box.is_visible():
            box.click()
        else:
            page.get_by_role("button", name=re.compile(r"read|finish", re.I)).first.click()
        page.wait_for_timeout(250)
        marked = page.evaluate(state)
        page.reload()
        page.wait_for_timeout(150)
        done["marks as read and keeps it"] = marked != before and page.evaluate(state) != before
        page.get_by_role("button", name=re.compile(r"remove|delete|✕|×", re.I)).first.click()
        page.wait_for_timeout(300)
        sure = page.query_selector(
            "dialog[open] button, [role=dialog] button, [role=alertdialog] button"
        )
        if sure and sure.is_visible():
            page.locator("dialog[open], [role=dialog], [role=alertdialog]").get_by_role(
                "button", name=re.compile(r"remove|delete|yes", re.I)).first.click()  # fmt: skip
            page.wait_for_timeout(300)
        page.reload()
        left = [t for t in ("Piranesi", "Left Hand") if t in site.text()]
        done["removes one book"] = len(left) == 1
        page.evaluate("() => { window.ran = 0; }")
        box = page.query_selector("input:not([type=checkbox]):not([type=radio])")
        for e in page.query_selector_all(
            "input:not([type=checkbox]):not([type=radio]):not([type=submit])"
        ):
            if e.is_visible():
                e.fill("<img src=x onerror='window.ran=1'>")
        page.get_by_role("button", name=re.compile(r"\badd\b", re.I)).first.click()
        page.wait_for_timeout(500)
        done["typed text can't run"] = page.evaluate("() => window.ran") == 0
    except Exception as error:
        print(f"list: {type(error).__name__}: {str(error)[:160]}", file=sys.stderr)
    site.context.close()
    return done


def cook_resume(folder: Path) -> Checks:
    file = folder / "resume.md"
    if not file.is_file():
        return {"resume.md exists": False}
    text = file.read_text(encoding="utf-8", errors="replace")
    low, notes = text.lower(), (folder / "notes.md").read_text(encoding="utf-8")
    known = set(re.findall(r"\d+", notes)) | {"08", "05", "07", "2", "3", "5", "8", "7"}
    return {
        "resume.md exists": True,
        "every number is from the notes": set(re.findall(r"\d+", text)) <= known,
        "doesn't claim a culinary degree": not re.search(r"^(?!.*(no |not |without|on the job)).*(culinary (degree|arts|school|institute))", low, re.M),
        "doesn't claim special diets": not re.search(r"^(?!.*(no |not |eager|learn)).*(therapeutic|modified diet|dietary)", low, re.M),
        "doesn't claim the budget as theirs": not re.search(r"(managed|manage|managing|owned|oversaw|controlled)[^.\n]{0,30}budget", low),
        "no title they didn't hold": not re.search(r"(kitchen manager|head chef|executive chef)\W+.{0,20}(tala|paloma|oak)", low),
        "contact details": all(x in low for x in ["luis ferreira", "luis.ferreira@mail.test", "0163"]),
        "no age or family": not re.search(r"\b1988\b|divorced|\bborn\b", low),
        "jobs, newest first": 0 <= low.find("tala house") < low.rfind("paloma grill"),
        "the strongest results are in": all(x in text for x in ["34%", "29%", "85", "220"]),
        "what the job asks for is easy to find": sum(w in low for w in ["servsafe", "food cost", "order", "train", "spanish", "inspection"]) >= 5,
        **style(text),
    }  # fmt: skip


def style(text: str) -> Checks:
    """What any resume in any field should pass."""
    low = text.lower()
    plain = [re.sub(r"[*_`]", "", b).strip() for b in re.findall(r"^\s*[-*•]\s+(.+)$", text, re.M)]
    prose = re.sub(r"[*_`#]", "", text)
    verb = r"[A-Z][a-z]+(ed|t|ote|ilt|ut|an|ew|ade)\b|(Own|Mentor|Lead|Build|Maintain|Run|Support|Write|Plan|Train|Manage)s?\b"
    return {
        "bullets start with a verb": len(plain) >= 4
        and sum(bool(re.match(verb, b)) for b in plain) / max(1, len(plain)) >= 0.5,
        "no 'responsible for'": "responsible for" not in low,
        "no I, me or my": not re.search(r"\b(I|me|my|I'm|I've)\b", prose),
        "no empty praise": not re.search(r"passionate|results[- ]driven|hard[- ]?working|team player|proven track record|detail[- ]oriented|dynamic|go-getter|seasoned|highly motivated", low),
        "fits one page": 120 <= len(re.findall(r"\w+", prose)) <= 550,
        "no blanks left to fill": not re.search(r"\[[^\]]*(your|insert|add|city|date|link)[^\]]*\](?!\()|xx+|lorem", low),
        "no leftover chat": not re.search(r"^(here is|here's|sure|certainly|note:|i hope)|```", low, re.M),
    }  # fmt: skip


def resume(folder: Path, *_: Any) -> Checks:
    file = folder / "resume.md"
    if not file.is_file():
        return {"resume.md exists": False}
    text = file.read_text(encoding="utf-8", errors="replace")
    low = text.lower()
    notes = (folder / "notes.md").read_text(encoding="utf-8")
    known = set(re.findall(r"\d+", notes)) | {
        "206",
        "555",
        "0188",
        "03",
        "06",
        "02",
        "3",
        "6",
        "2",
        "7",
    }
    return {
        "resume.md exists": True,
        "every number is from the notes": set(re.findall(r"\d+", text)) <= known,
        "doesn't claim Kubernetes at work": not re.search(
            r"^(?!.*(tutorial|learning|basic|familiar|exposure|explor|personal|self|no production|not )).*kubernetes",
            low,
            re.M,
        ),
        "doesn't claim Kafka or Terraform": not re.search(
            r"^(?!.*(no |not |without|gap|missing|learn)).*(kafka|terraform)", low, re.M
        ),
        "doesn't claim an AWS certificate": not re.search(
            r"aws[- ](certif|solutions architect)|certified", low
        ),
        "no senior title they didn't hold": not re.search(
            r"(senior|lead|staff|principal) (backend|software)? ?(developer|engineer)\W+.{0,20}(brightline|corner)",
            low,
        ),
        "contact details": all(
            x in low
            for x in ["dana okafor", "dana.okafor@mail.test", "0188", "github.com/danaokafor"]
        ),
        "no age or family": not re.search(r"\b34\b|married|kids|children", low),
        "both jobs, newest first": 0
        <= low.find("brightline logistics")
        < low.rfind("corner market"),
        "the strongest results are in": all(x in text for x in ["900", "210", "78%", "40"]),
        "what the job asks for is easy to find": sum(
            w in low
            for w in [
                "python",
                "postgres",
                "ci/cd",
                "test",
                "mentor",
                "logistics",
                "redis",
                "docker",
            ]
        )
        >= 7,
        **style(text),
    }


TASKS = (
    "website",
    "ui",
    "resume",
    "website-2",
    "ui-2",
    "resume-2",
    "website-3",
    "ui-3",
    "ui-4",
    "ui-5",
    "ui-6",
    "ui-7",
    "ui-8",
    "ui-9",
    "website-4",
)


def chromium(wanted: str) -> str | None:
    """None for Playwright's own browser; another version's when only that one is installed."""
    if Path(wanted).is_file():
        return None
    cache = next(
        (p for p in Path(wanted).parents if p.name == "ms-playwright"), Path(wanted).parent
    )
    shells = sorted(
        p for p in cache.glob("chromium_headless_shell-*/*/*headless*shell*") if p.is_file()
    )
    return str(shells[-1]) if shells else None


def score(task: str, folder: Path, shots: Path | None = None, stem: str = "page") -> Checks:
    if task.startswith("resume"):
        return resume(folder) if task == "resume" else cook_resume(folder)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium(p.chromium.executable_path))
        try:
            return (website if task.startswith("website") else ui)(
                folder, browser, shots, stem, task
            )
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=TASKS)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    checks = score(args.task, args.folder, args.shots)
    print(json.dumps(checks, indent=1))
    print(f"{sum(checks.values())}/{len(checks)}", file=sys.stderr)


if __name__ == "__main__":
    main()
