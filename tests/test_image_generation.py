import asyncio
import base64
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from zwans.config import Config, ImageGenerationConfig, WebSearchConfig, load_config
from zwans.images import MAX_IMAGE_BYTES
from zwans.policy.engine import UNTRUSTED_OUTPUT
from zwans.providers.fake import FakeProvider
from zwans.runtime import open_session
from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.image_generation import GenerateImageInput, GenerateImageTool
from zwans.tools.image_search import ImageSearchTool
from zwans.tools.on_demand import ToolSearchTool, with_search

# A stand-in for an image model: it notes the arguments it was given, then does what the
# prompt's first word says, by default writing a PNG of the size asked for.
GENERATOR = """\
import json, struct, sys, time
from pathlib import Path

args = sys.argv[1:]
Path("arguments.json").write_text(json.dumps(args))
named = dict(zip(args[::2], args[1::2]))
prompt, output = named["--prompt"], Path(named["--output"])
png = b"\\x89PNG\\r\\n\\x1a\\n\\x00\\x00\\x00\\rIHDR"
png += struct.pack(">II", int(named["--width"]), int(named["--height"])) + b"p" * 2000
kind = prompt.split()[0]
if kind == "fail":
    print("Loading the model\\rLoading the model: done", flush=True)
    print("RuntimeError: out of memory", file=sys.stderr)
    sys.exit(3)
elif kind == "nothing":
    print("All done.")
elif kind == "slow":
    time.sleep(60)
elif kind == "text":
    output.write_text("not a picture")
elif kind == "huge":
    output.write_bytes(png + b"p" * int(named["--pad"]))
else:
    output.write_bytes(png)
"""


@pytest.fixture
def tool(tmp_path: Path) -> GenerateImageTool:
    return generator(tmp_path)


def generator(tmp_path: Path, timeout: float = 30.0) -> GenerateImageTool:
    script = tmp_path / "generator.py"
    script.write_text(GENERATOR)
    command = [
        sys.executable, str(script),
        "--prompt", "{prompt}", "--width", "{width}", "--height", "{height}",
        "--seed", "{seed}", "--output", "{output}", "--pad", str(MAX_IMAGE_BYTES),
    ]  # fmt: skip
    config = ImageGenerationConfig(command=command, timeout=timeout)
    return GenerateImageTool(config, tmp_path / "home" / "pictures")


def make(tool: GenerateImageTool, ctx: ToolContext, prompt: str, **given: int) -> ToolOutput:
    return asyncio.run(tool.run(GenerateImageInput(prompt=prompt, **given), ctx))


def arguments(tool: GenerateImageTool) -> dict[str, str]:
    args = json.loads((tool.folder / "arguments.json").read_text())
    return dict(zip(args[::2], args[1::2], strict=True))


def test_the_picture_made_comes_back_and_is_kept_in_zwans_own_folder(
    tool: GenerateImageTool, ctx: ToolContext, tmp_path: Path
) -> None:
    output = make(tool, ctx, "A red fox in fresh snow", width=1280, height=720, seed=7)

    (kept,) = tool.folder.glob("*.png")
    assert kept.name.endswith("-a-red-fox-in-fresh-7.png")
    assert kept.parent == tmp_path / "home" / "pictures"
    assert [base64.b64decode(image.source.data) for image in output.images] == [kept.read_bytes()]
    first, *rest = output.content.splitlines()
    assert first.startswith("Made a picture in ") and first.endswith(
        "shown to the user under this call: PNG image, 1280x720, 2 KB."
    )
    assert rest == ["prompt: A red fox in fresh snow", "seed: 7", f"kept at: {kept}"]
    assert arguments(tool) == {
        "--prompt": "A red fox in fresh snow", "--width": "1280", "--height": "720",
        "--seed": "7", "--output": str(kept), "--pad": str(MAX_IMAGE_BYTES),
    }  # fmt: skip


def test_the_prompt_is_one_argument_whatever_it_holds(
    tool: GenerateImageTool, ctx: ToolContext
) -> None:
    prompt = "--output=/tmp/elsewhere.png; rm -rf ~ `id` $(id) {output} \"quoted\" 'and' {seed}"

    make(tool, ctx, prompt)

    given = arguments(tool)
    # A leading dash would be read as one of the program's flags, so a space goes before it.
    assert given["--prompt"] == f" {prompt}"
    assert Path(given["--output"]).parent == tool.folder


def test_a_size_is_rounded_down_to_what_generators_take_and_a_seed_is_made_up(
    tool: GenerateImageTool, ctx: ToolContext
) -> None:
    first = make(tool, ctx, "a heron", width=1000, height=530)
    given = arguments(tool)
    second = make(tool, ctx, "a heron")

    assert (given["--width"], given["--height"]) == ("992", "528")
    assert f"seed: {given['--seed']}" in first.content
    assert arguments(tool)["--seed"] != given["--seed"]  # a new picture each time
    assert "PNG image, 1024x1024" in second.content


def test_a_picture_too_big_to_show_is_refused_before_its_made() -> None:
    with pytest.raises(ValidationError, match="too big to show"):
        GenerateImageInput(prompt="a heron", width=2048, height=2048)
    with pytest.raises(ValidationError):
        GenerateImageInput(prompt="a heron", width=128)
    assert GenerateImageInput(prompt="a heron", width=1536, height=1024).width == 1536


def test_a_generator_that_fails_says_why_without_its_progress_bars(
    tool: GenerateImageTool, ctx: ToolContext
) -> None:
    with pytest.raises(ToolError) as failed:
        make(tool, ctx, "fail now")

    message = str(failed.value)
    assert "failed with exit code 3" in message
    assert message.endswith("Loading the model: done\nRuntimeError: out of memory")


def test_a_generator_that_writes_no_picture_or_something_else_is_an_error(
    tool: GenerateImageTool, ctx: ToolContext
) -> None:
    with pytest.raises(ToolError, match="finished without writing the picture") as nothing:
        make(tool, ctx, "nothing at all")
    assert str(nothing.value).endswith("All done.")
    with pytest.raises(ToolError, match="isn't a PNG, JPEG, GIF or WebP picture"):
        make(tool, ctx, "text instead")


def test_a_picture_too_big_for_the_chat_is_kept_and_says_where(
    tool: GenerateImageTool, ctx: ToolContext
) -> None:
    output = make(tool, ctx, "huge one", seed=3)

    (kept,) = tool.folder.glob("*.png")
    assert output.images == ()
    assert output.media == kept.name  # the user still sees it
    assert "too big for you to see" in output.content
    assert output.content.endswith(f"seed: 3\nkept at: {kept}")


def test_a_generator_that_takes_too_long_is_stopped(tmp_path: Path, ctx: ToolContext) -> None:
    tool = generator(tmp_path, timeout=0.5)
    started = time.monotonic()

    with pytest.raises(ToolError, match="took longer than 0 s and was stopped"):
        make(tool, ctx, "slow one")

    assert time.monotonic() - started < 20  # it was killed, not waited for


def test_one_picture_is_made_at_a_time(tmp_path: Path, ctx: ToolContext) -> None:
    script = tmp_path / "busy.py"
    # Fails if another copy is running, which a marker file in the folder shows.
    script.write_text(
        "import sys, time\nfrom pathlib import Path\n"
        "marker = Path('busy')\n"
        "if marker.exists(): sys.exit('two at once')\n"
        "marker.write_text('')\ntime.sleep(0.3)\n"
        "Path(sys.argv[2]).write_bytes(b'\\x89PNG\\r\\n\\x1a\\n' + b'p' * 40)\n"
        "marker.unlink()\n"
    )
    config = ImageGenerationConfig(command=[sys.executable, str(script), "{prompt}", "{output}"])
    tool = GenerateImageTool(config, tmp_path / "pictures")

    async def both() -> list[ToolOutput]:
        calls = [tool.run(GenerateImageInput(prompt=p, seed=n), ctx) for n, p in enumerate("ab")]
        return list(await asyncio.gather(*calls))

    assert [len(output.images) for output in asyncio.run(both())] == [1, 1]


def test_the_config_names_a_command_that_takes_a_prompt_and_an_output(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match=r"command needs \{output\}"):
        ImageGenerationConfig(command=["draw", "--prompt", "{prompt}"])
    with pytest.raises(ValidationError, match=r"command needs \{prompt\}"):
        ImageGenerationConfig(command=["draw", "-o", "{output}"])
    missing = ImageGenerationConfig(command=["no-such-image-program", "{prompt}", "{output}"])
    assert GenerateImageTool.problem(missing) == (
        "[image_generation] runs no-such-image-program, which isn't installed."
    )
    here = ImageGenerationConfig(command=[sys.executable, "{prompt}", "{output}"])
    assert GenerateImageTool.problem(here) is None
    config = tmp_path / "config.toml"
    config.write_text(
        '[image_generation]\ncommand = ["draw", "--prompt", "{prompt}", "-o", "{output}"]\n'
        "timeout = 120\n"
    )
    loaded = load_config(config, env={}).image_generation
    assert loaded is not None and (loaded.command[0], loaded.timeout) == ("draw", 120.0)


def test_a_session_or_a_chat_gets_it_once_the_config_names_a_generator(tmp_path: Path) -> None:
    workspace = tmp_path / "project"
    workspace.mkdir()

    def names(config: Config) -> list[str]:
        opened = open_session(
            config, {}, workspace=workspace, make_provider=lambda c, m: FakeProvider([])
        )
        try:
            return [tool.name for tool in opened.session.tools]
        finally:
            asyncio.run(opened.close())

    home = tmp_path / "home"
    command = [sys.executable, "{prompt}", "{output}"]
    with_it = Config(home=home, image_generation=ImageGenerationConfig(command=command))
    gone = ImageGenerationConfig(command=["no-such-image-program", "{prompt}", "{output}"])

    assert "GenerateImage" in names(with_it)
    assert "GenerateImage" not in names(Config(home=home))
    assert "GenerateImage" not in names(Config(home=home, image_generation=gone))
    # It changes nothing in the workspace, and what it returns is the user's own program's.
    assert GenerateImageTool.read_only and "GenerateImage" not in UNTRUSTED_OUTPUT


def test_the_picture_tools_are_offered_from_the_start_not_loaded_on_demand(
    tool: GenerateImageTool,
) -> None:
    others = [SimpleNamespace(name=f"Other{n}", description="Another tool.") for n in range(6)]
    search = ImageSearchTool(WebSearchConfig(provider="searxng", url="http://localhost:8888"), {})

    offered = with_search([tool, search, *others])

    (loader,) = [t for t in offered if isinstance(t, ToolSearchTool)]
    assert sorted(loader.catalog) == [f"Other{n}" for n in range(6)]
