"""What this terminal can show, and leaving it as it was found."""

import base64
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping
from typing import TextIO

from prompt_toolkit.input import Input
from prompt_toolkit.input.typeahead import store_typeahead
from prompt_toolkit.output import ColorDepth, Output

from zwans.cli.input import _key_presses

if sys.platform != "win32":
    import select
    import termios
    import tty

# Mouse reporting, bracketed paste and the alternate screen off, the cursor and colours back.
# prompt_toolkit does this itself as it closes; this is for when it couldn't.
RESTORE = (
    "\x1b[?2026l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?1015l\x1b[?2004l"
    "\x1b[?1049l\x1b[?25h\x1b[0m"
)
BACKGROUND = re.compile(
    rb"\x1b\]11;rgba?:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)[^\x07\x1b]*(?:\x07|\x1b\\)"
)
ATTRIBUTES = re.compile(
    rb"\x1b\[\?[0-9;]*c"
)  # what every terminal answers, so nothing is waited for
# Around each frame, so a terminal that can shows it whole rather than as it comes in.
FRAME_START, FRAME_END = "\x1b[?2026h", "\x1b[?2026l"
WAIT = 0.25  # seconds for the terminal to say its background; longer over SSH
MOST_COPIED = 74_000  # characters some terminals take at once (OSC 52)


def can_show(env: Mapping[str, str] = os.environ) -> bool:
    """Whether there's a terminal at both ends that can be drawn on."""
    return sys.stdin.isatty() and sys.stdout.isatty() and env.get("TERM", "") != "dumb"


def colour_depth(output: Output, env: Mapping[str, str] = os.environ) -> ColorDepth:
    """How many colours to use: none with NO_COLOR, all of them when the terminal says it
    has them, and otherwise what its name (TERM) promises."""
    if env.get("NO_COLOR"):
        return ColorDepth.DEPTH_1_BIT
    if chosen := env.get("PROMPT_TOOLKIT_COLOR_DEPTH"):
        try:
            return ColorDepth(chosen)
        except ValueError:
            pass
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return ColorDepth.DEPTH_24_BIT
    term = env.get("TERM", "")
    if term in ("linux", "ansi", "xterm", "screen", "vt100", "vt220", "xterm-16color"):
        return ColorDepth.DEPTH_4_BIT
    if term.endswith("-direct"):
        return ColorDepth.DEPTH_24_BIT
    return output.get_default_color_depth()


def is_dark(input: Input, env: Mapping[str, str] = os.environ) -> bool:
    """Whether the terminal's background is dark. It's asked; one that doesn't answer is
    taken to be dark, as most are."""
    if said := env.get("COLORFGBG"):  # "15;0": the text's colour, then the background's
        back = said.rpartition(";")[2]
        if back.isdigit():
            return int(back) not in (7, 15)
    answer = _ask_background(input, WAIT * 4 if env.get("SSH_TTY") else WAIT)
    return True if answer is None else answer


def _ask_background(input: Input, wait: float) -> bool | None:
    got = _asked(b"\x1b]11;?\x1b\\\x1b[c", wait)
    dark, rest = read_background(got)
    if rest:  # what the person typed meanwhile
        store_typeahead(input, _key_presses(rest))
    return dark


def _asked(question: bytes, wait: float) -> bytes:
    """What comes back when the terminal is sent `question`, until it has answered."""
    got = b""
    if sys.platform != "win32":
        try:
            fd = sys.stdin.fileno()
            saved = termios.tcgetattr(fd)
        except (OSError, ValueError, termios.error):
            return got
        try:
            tty.setcbreak(fd, termios.TCSANOW)
            os.write(sys.stdout.fileno(), question)
            ends = time.monotonic() + wait
            while not ATTRIBUTES.search(got) and (left := ends - time.monotonic()) > 0:
                if select.select([fd], [], [], left)[0]:
                    chunk = os.read(fd, 1024)
                    if not chunk:
                        break
                    got += chunk
        except OSError:
            pass
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, saved)
    return got


def read_background(got: bytes) -> tuple[bool | None, bytes]:
    """What a terminal answered: whether its background is dark, and the rest of the bytes,
    which it didn't send as an answer."""
    dark = None
    if found := BACKGROUND.search(got):
        red, green, blue = (int(part, 16) / (16 ** len(part) - 1) for part in found.groups())
        dark = 0.299 * red + 0.587 * green + 0.114 * blue < 0.5
    return dark, ATTRIBUTES.sub(b"", BACKGROUND.sub(b"", got))


def restore(stream: TextIO) -> None:
    """Leave the terminal as it was found. After SIGHUP `stream` leads nowhere (see
    executor/shutdown.py), but the terminal may still be there, so it's opened again."""
    try:
        if stream.isatty():
            stream.write(RESTORE)
            stream.flush()
        elif sys.platform != "win32":
            with open("/dev/tty", "w") as tty:
                tty.write(RESTORE)
    except (OSError, ValueError):
        pass  # the terminal is gone


def copy(text: str, output: Output, env: Mapping[str, str] = os.environ) -> bool:
    """Put `text` on the clipboard, with this machine's own command, or through the terminal
    over SSH and where there's no command. Whether it was sent: a terminal doesn't say
    whether it took it."""
    remote = bool(env.get("SSH_TTY") or env.get("SSH_CONNECTION"))
    commands = [["pbcopy"], ["clip.exe"]]
    if env.get("WAYLAND_DISPLAY"):
        commands.insert(0, ["wl-copy"])
    if env.get("DISPLAY"):
        commands += [["xclip", "-selection", "clipboard"], ["xsel", "-ib"]]
    for command in commands if not remote else []:
        if shutil.which(command[0]) is None:
            continue
        encoding = "utf-16-le" if command[0] == "clip.exe" else "utf-8"
        try:
            subprocess.run(
                command,
                input=text.encode(encoding, "replace"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=True,
            )
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    coded = base64.b64encode(text.encode("utf-8", "replace")).decode()
    if len(coded) > MOST_COPIED:
        return False
    output.write_raw(f"\x1b]52;c;{coded}\x07")
    output.flush()
    return True
