"""What this computer has to run a model with: its memory, its chip, and its graphics card.

Read once, with what the system already has: `sysctl` on macOS, /proc and /sys on Linux, the
memory call on Windows, and `nvidia-smi` where it's installed. Anything that can't be read is
left out rather than guessed, so a machine with a card Zwans doesn't know how to ask reads as
having none.
"""

import ctypes
import functools
import os
import platform
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

GB = 1024**3
Run = Callable[[Sequence[str]], str | None]


@dataclass(frozen=True)
class Machine:
    system: str  # "macOS", "Linux", "Windows"
    chip: str  # the processor's name, or "" when it can't be read
    cores: int | None
    memory: int  # bytes of RAM; 0 when it can't be read
    gpu: str = ""  # the graphics card that runs models, or ""
    gpu_memory: int | None = None  # the card's own memory in bytes; None if it has none
    unified: bool = False  # the processor and graphics share one memory (Apple silicon)
    disk_free: int | None = None  # bytes free where models are kept

    @property
    def summary(self) -> str:
        """One line, as "Apple M5 · 32 GB shared with graphics"."""
        parts = [self.chip or self.system]
        if self.memory:
            shared = " shared with graphics" if self.unified else " RAM"
            parts.append(f"{gigabytes(self.memory)}{shared}")
        if self.gpu and not self.unified:
            own = f", {gigabytes(self.gpu_memory)}" if self.gpu_memory else ""
            parts.append(f"{self.gpu}{own}")
        elif not self.unified:
            parts.append("no graphics card found")
        return " · ".join(parts)


def gigabytes(size: int | None) -> str:
    """A size as people say it: "32 GB", "4.7 GB"."""
    if not size:
        return "unknown"
    amount = size / GB
    return f"{amount:.0f} GB" if amount >= 10 or amount == int(amount) else f"{amount:.1f} GB"


def run(command: Sequence[str]) -> str | None:
    """A command's output, or None if it isn't there, fails, or takes over two seconds."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=2.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _number(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except ValueError:
        return None


def nvidia(run: Run = run) -> tuple[str, int] | None:
    """The NVIDIA cards, from nvidia-smi: the first one's name and all their memory."""
    out = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    cards = []
    for line in (out or "").splitlines():
        name, _, megabytes = line.rpartition(",")
        size = _number(megabytes)
        if name.strip() and size:
            cards.append((name.strip(), size * 1024**2))
    if not cards:
        return None
    name = cards[0][0] if len(cards) == 1 else f"{len(cards)} x {cards[0][0]}"
    return name, sum(size for _, size in cards)


def amd(sys_root: Path = Path("/sys")) -> tuple[str, int] | None:
    """An AMD card's memory on Linux, which its driver writes under /sys."""
    best = 0
    for found in sys_root.glob("class/drm/card*/device/mem_info_vram_total"):
        try:
            best = max(best, int(found.read_text().strip()))
        except (OSError, ValueError):
            continue
    # Under 2 GB is a laptop's built-in graphics, which borrow RAM and run no model.
    return ("AMD graphics", best) if best >= 2 * GB else None


def mac(run: Run = run, machine: str = "") -> Machine:
    def sysctl(name: str) -> str:
        return (run(["sysctl", "-n", name]) or "").strip()

    apple = (machine or platform.machine()) == "arm64"
    chip = sysctl("machdep.cpu.brand_string")
    return Machine(
        system="macOS",
        chip=chip,
        cores=_number(sysctl("hw.physicalcpu")),
        memory=_number(sysctl("hw.memsize")) or 0,
        # An Intel Mac's graphics don't run models: Ollama and the rest use its processor.
        gpu=chip if apple else "",
        unified=apple,
    )


def linux(run: Run = run, proc: Path = Path("/proc"), sys_root: Path = Path("/sys")) -> Machine:
    def read(name: str) -> str:
        try:
            return (proc / name).read_text()
        except OSError:
            return ""

    memory = 0
    for line in read("meminfo").splitlines():
        if line.startswith("MemTotal:"):
            memory = (_number(line.split()[1]) or 0) * 1024
    chip = ""
    for line in read("cpuinfo").splitlines():
        if line.lower().startswith("model name"):
            chip = line.partition(":")[2].strip()
            break
    card = nvidia(run) or amd(sys_root)
    return Machine(
        system="Linux",
        chip=chip,
        cores=os.cpu_count(),
        memory=memory,
        gpu=card[0] if card else "",
        gpu_memory=card[1] if card else None,
    )


def windows(run: Run = run) -> Machine:
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong)
            for name in ("total", "free", "page", "page_free", "virtual", "virtual_free", "extra")
        ]

    status = Status()
    status.length = ctypes.sizeof(Status)
    memory = 0
    kernel = getattr(getattr(ctypes, "windll", None), "kernel32", None)
    if kernel is not None and kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
        memory = int(status.total)
    card = nvidia(run)
    return Machine(
        system="Windows",
        chip=platform.processor(),
        cores=os.cpu_count(),
        memory=memory,
        gpu=card[0] if card else "",
        gpu_memory=card[1] if card else None,
    )


@functools.cache
def detect() -> Machine:
    """This computer. Read once: none of it changes while Zwans runs but the free disk."""
    system = platform.system()
    found = mac() if system == "Darwin" else windows() if system == "Windows" else linux()
    try:
        free = shutil.disk_usage(Path.home()).free
    except OSError:
        free = None
    return Machine(**{**found.__dict__, "disk_free": free})
