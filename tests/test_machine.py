"""Reading what this computer has, from each system's own answers."""

from collections.abc import Sequence
from pathlib import Path

from zwans import machine
from zwans.machine import GB, Machine


def answers(found: dict[str, str]) -> machine.Run:
    def run(command: Sequence[str]) -> str | None:
        return found.get(" ".join(command))

    return run


def test_an_apple_silicon_mac_shares_its_memory_with_its_graphics() -> None:
    run = answers(
        {
            "sysctl -n hw.memsize": "34359738368\n",
            "sysctl -n machdep.cpu.brand_string": "Apple M5\n",
            "sysctl -n hw.physicalcpu": "10\n",
        }
    )
    found = machine.mac(run, "arm64")
    assert found == Machine("macOS", "Apple M5", 10, 32 * GB, gpu="Apple M5", unified=True)
    assert found.summary == "Apple M5 · 32 GB shared with graphics"


def test_an_intel_mac_has_no_graphics_that_run_models() -> None:
    run = answers(
        {"sysctl -n hw.memsize": "17179869184", "sysctl -n machdep.cpu.brand_string": "Intel i7"}
    )
    found = machine.mac(run, "x86_64")
    assert not found.unified and found.gpu == "" and found.cores is None
    assert found.summary == "Intel i7 · 16 GB RAM · no graphics card found"


def test_what_cannot_be_read_is_left_out_not_guessed() -> None:
    found = machine.mac(answers({}), "arm64")
    assert found.memory == 0 and found.chip == "" and found.summary == "macOS"


def linux_files(tmp_path: Path) -> tuple[Path, Path]:
    proc, sys_root = tmp_path / "proc", tmp_path / "sys"
    proc.mkdir()
    (proc / "meminfo").write_text("MemTotal:       65803196 kB\nMemFree:  1 kB\n")
    (proc / "cpuinfo").write_text("processor : 0\nmodel name\t: AMD Ryzen 9 7950X\n")
    return proc, sys_root


def test_linux_reads_its_memory_its_chip_and_its_nvidia_cards(tmp_path: Path) -> None:
    proc, sys_root = linux_files(tmp_path)
    smi = "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits"
    one = machine.linux(answers({smi: "NVIDIA GeForce RTX 4090, 24564\n"}), proc, sys_root)
    assert one.chip == "AMD Ryzen 9 7950X" and one.memory == 65803196 * 1024
    assert one.gpu == "NVIDIA GeForce RTX 4090" and one.gpu_memory == 24564 * 1024**2
    assert one.summary == "AMD Ryzen 9 7950X · 63 GB RAM · NVIDIA GeForce RTX 4090, 24 GB"
    two = machine.linux(answers({smi: "RTX 3090, 24576\nRTX 3090, 24576\n"}), proc, sys_root)
    assert two.gpu == "2 x RTX 3090" and two.gpu_memory == 48 * GB


def test_linux_reads_an_amd_card_but_not_built_in_graphics(tmp_path: Path) -> None:
    proc, sys_root = linux_files(tmp_path)
    card = sys_root / "class/drm/card0/device"
    card.mkdir(parents=True)
    (card / "mem_info_vram_total").write_text(f"{16 * GB}\n")
    assert machine.linux(answers({}), proc, sys_root).gpu_memory == 16 * GB
    (card / "mem_info_vram_total").write_text(f"{GB // 2}\n")
    none = machine.linux(answers({}), proc, sys_root)
    assert none.gpu == "" and none.gpu_memory is None
    assert none.summary.endswith("no graphics card found")


def test_sizes_read_as_people_say_them() -> None:
    assert machine.gigabytes(32 * GB) == "32 GB"
    assert machine.gigabytes(int(4.7 * GB)) == "4.7 GB"
    assert machine.gigabytes(8 * GB) == "8 GB"
    assert machine.gigabytes(None) == "unknown"


def test_this_computer_can_be_read() -> None:
    here = machine.detect()
    assert here.system in ("macOS", "Linux", "Windows") and here.memory > 0
