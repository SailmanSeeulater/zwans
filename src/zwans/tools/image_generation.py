"""The GenerateImage tool: make a picture from a description and show it in the chat.

Zwans generates nothing itself, and neither do the models it talks to: Claude writes and
reads, and doesn't draw. So this runs a program you name under [image_generation] in the
config, one that takes a prompt and writes a picture, such as mflux's
`mflux-generate-z-image-turbo` on a Mac. The picture comes back with the call's result, as
ImageSearch's do: the web UI shows it under the call, and a model that reads images sees it,
so it can look at what it made and try again.

The program runs on this machine as you, not in the session's executor: it needs the GPU and
the weights it downloaded, which a jail or a container doesn't have. What it's given is the
config's command with the call's values filled in, each argument passed as it is with no
shell to read it, so a prompt can't become a second command or another flag's value.

The picture is kept in Zwans's own folder, `pictures` under its home, and not in the
workspace: generating changes nothing in the project, so it's allowed in every mode, and a
picture the user wants in the project is copied there like any file, which the policy judges
as usual. One picture is made at a time, since a generator holds several gigabytes while it
runs.
"""

import asyncio
import contextlib
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from zwans.config import ImageGenerationConfig
from zwans.images import MAX_IMAGE_BYTES, ImageError, describe, image_block, media_type
from zwans.tools.base import ToolContext, ToolError, ToolOutput

SIDE = 16  # generators take sizes in multiples of this
SMALLEST, LARGEST = 256, 2048  # pixels on a side
# A PNG of a detailed picture is about 1.5 bytes a pixel, and one over MAX_IMAGE_BYTES can't
# be shown, so the area asked for stays under what fits with room to spare.
MOST_PIXELS = 1_600_000
ERROR_LINES = 12  # of the program's output, in the error when it fails
PLACEHOLDER = re.compile(r"\{(prompt|width|height|seed|output)\}")
# Where programs installed for one user go, which a server started by the desktop app or at
# login doesn't have on its PATH.
EXTRA_PATH = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")


class GenerateImageInput(BaseModel):
    prompt: str = Field(
        min_length=1,
        description="What the picture shows, described in full: the subject, the setting, "
        "the light, the style (a photograph, a watercolor, a diagram). Put words that should "
        "appear in the picture in quotes.",
    )
    width: int = Field(default=1024, ge=SMALLEST, le=LARGEST, description="Pixels wide.")
    height: int = Field(default=1024, ge=SMALLEST, le=LARGEST, description="Pixels high.")
    seed: int | None = Field(
        default=None,
        ge=0,
        lt=2**31,
        description="Leave out for a new picture each time. Give a result's seed to make "
        "that picture again, or nearly, with a changed prompt.",
    )

    @model_validator(mode="after")
    def _fits(self) -> "GenerateImageInput":
        if self.width * self.height > MOST_PIXELS:
            raise ValueError(
                f"{self.width}x{self.height} is too big to show: width times height can be "
                f"at most {MOST_PIXELS:,}, as 1024x1024, 1280x720, 1536x1024 or 832x1216"
            )
        return self


class GenerateImageTool:
    name = "GenerateImage"
    description = (
        "Make a new picture from a description and show it to the user in the chat. Use it "
        "when the user asks you to generate, draw, design or imagine a picture; to find an "
        "existing picture of a real person, place or thing, search for one instead. It runs "
        "an image model on this machine and takes from a few seconds to a few minutes. The "
        "picture appears under this call, and you see it too if you can read images; don't "
        "repeat it as a Markdown image link. The result says where the file is kept, outside "
        "the workspace: copy it into the project only if the user wants it there."
    )
    input_model = GenerateImageInput
    # Nothing in the workspace changes: the picture goes to Zwans's own folder.
    read_only = True

    def __init__(self, config: ImageGenerationConfig, folder: Path) -> None:
        self.config = config
        self.folder = folder  # where pictures are kept
        self._one_at_a_time = asyncio.Lock()

    @classmethod
    def problem(cls, config: ImageGenerationConfig) -> str | None:
        """Why this can't be used yet, or None when it can."""
        if _program(config.command[0]) is None:
            return f"[image_generation] runs {config.command[0]}, which isn't installed."
        return None

    async def run(self, args: GenerateImageInput, ctx: ToolContext) -> ToolOutput:
        program = _program(self.config.command[0])
        if program is None:
            raise ToolError(
                f"{self.config.command[0]}, the program [image_generation] in the config "
                "names, isn't installed. Tell the user; trying again won't help."
            )
        width, height = args.width // SIDE * SIDE, args.height // SIDE * SIDE
        seed = args.seed if args.seed is not None else secrets.randbelow(2**31)
        self.folder.mkdir(parents=True, exist_ok=True)
        output = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{slug(args.prompt)}-{seed}.png"
        values = {
            # An argument that starts with a dash would be read as one of the program's flags.
            "prompt": f" {args.prompt}" if args.prompt.startswith("-") else args.prompt,
            "width": str(width),
            "height": str(height),
            "seed": str(seed),
            "output": str(output),
        }
        argv = [program, *(_filled(part, values) for part in self.config.command[1:])]
        async with self._one_at_a_time:
            started = time.monotonic()
            code, said = await _run(argv, self.folder, self.config.timeout)
            took = time.monotonic() - started
        if code != 0:
            raise ToolError(
                f"The image generator ({self.config.command[0]}) failed with exit code "
                f"{code}:\n{_last_lines(said)}"
            )
        try:
            data = output.read_bytes()
        except OSError as exc:
            raise ToolError(
                f"The image generator ({self.config.command[0]}) finished without writing "
                f"the picture it was asked for at {output}. What it said:\n{_last_lines(said)}"
            ) from exc
        made = f"prompt: {args.prompt}\nseed: {seed}\nkept at: {output}"
        try:
            image = image_block(data, output.name)
        except ImageError:
            if len(data) <= MAX_IMAGE_BYTES:
                raise ToolError(
                    f"The image generator wrote {output}, but it isn't a PNG, JPEG, GIF or "
                    "WebP picture, so it can't be shown."
                ) from None
            return ToolOutput(
                content=f"Made a {width}x{height} picture in {took:.0f} s, shown to the user "
                f"under this call. At {len(data) / 1_000_000:.1f} MB it's too big for you to "
                f"see.\n{made}",
                media=output.name if media_type(data) else "",
            )
        return ToolOutput(
            content=f"Made a picture in {took:.0f} s, shown to the user under this call: "
            f"{describe(data)}.\n{made}",
            images=(image,),
            media=output.name,
        )


async def _run(argv: list[str], cwd: Path, timeout: float) -> tuple[int, str]:
    """Runs the generator; returns its exit code and what it printed. Stopping the turn, or
    the time running out, stops it."""
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
    except OSError as exc:
        raise ToolError(f"Couldn't run the image generator, {argv[0]}: {exc}") from exc
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError as exc:
        raise ToolError(
            f"The image generator took longer than {timeout:.0f} s and was stopped. The "
            "first picture can take that long if the model's weights are still to download: "
            "the user can run the command once themselves to see."
        ) from exc
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return process.returncode or 0, out.decode("utf-8", "replace")


def _program(name: str) -> str | None:
    """The program to run: `name` where it is, or looked for on the PATH and where a user's
    own programs are installed."""
    expanded = os.path.expanduser(name)
    if os.sep in expanded:
        return expanded if os.access(expanded, os.X_OK) else None
    extra = [os.path.expanduser(folder) for folder in EXTRA_PATH]
    path = os.pathsep.join([os.environ.get("PATH", os.defpath), *extra])
    return shutil.which(expanded, path=path)


def _filled(part: str, values: dict[str, str]) -> str:
    """One of the command's arguments with its placeholders filled in. What's filled in isn't
    read again, so a prompt that holds {output} stays as written."""
    return PLACEHOLDER.sub(lambda match: values[match.group(1)], part)


def slug(prompt: str) -> str:
    """A few of the prompt's words, to tell the files apart by name."""
    words = re.findall(r"[a-z0-9]+", prompt.lower())[:5]
    return "-".join(words)[:40].strip("-") or "picture"


def _last_lines(said: str) -> str:
    """The end of what the program printed, without the progress bars it redrew in place."""
    lines = [line.rstrip("\r").rsplit("\r", 1)[-1].rstrip() for line in said.split("\n")]
    kept = [line for line in lines if line][-ERROR_LINES:]
    return "\n".join(kept) or "(it printed nothing)"
