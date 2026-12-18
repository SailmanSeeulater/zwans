"""The MakeVideo tool: make a GIF or a short video from pictures, or from part of a video.

Pictures become a slideshow, each held for a moment with a slow zoom and faded into the next,
or an animation, each one a frame. They can be files in the workspace or ones GenerateImage
made, so "make a GIF of a lighthouse through the day" is a few pictures and then this. Part of
a video becomes a GIF or a shorter video.

ffmpeg does the work, run where commands run (in the sandbox, if there is one) on copies in a
scratch folder, which goes when the call ends. What's made is kept with the generated
pictures, in Zwans's own folder, so making one changes nothing in the project and is allowed
in every mode. The web UI plays it under the call. The model gets a few of its frames, since
models read pictures and not video.
"""

import math
import secrets
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from zwans.images import dimensions, media_type
from zwans.messages import ImageBlock
from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.image_generation import slug
from zwans.tools.video import PROBE_TIMEOUT, clock, contact_sheet, parse_time, probe, run_ffmpeg

type Format = Literal["gif", "mp4"]

MOST_PICTURES = 60
MOST_SECONDS: dict[Format, float] = {"gif": 30.0, "mp4": 180.0}  # a GIF is big for its length
FPS: dict[Format, int] = {"gif": 15, "mp4": 30}
TALLEST = 1920  # pixels
WIDTH: dict[Format, int] = {"gif": 480, "mp4": 960}  # a GIF is ten times the size of an MP4
FADE = 0.6  # seconds from one picture to the next, or less when they're short
ZOOM = 0.12  # how much closer a picture gets while it's held
MAX_SOURCE_BYTES = 40_000_000
MAX_MADE_BYTES = 80_000_000  # the browser holds all of it to play it
MAKE_TIMEOUT = 600.0
SHEET_FRAMES = 4


class MakeVideoInput(BaseModel):
    images: list[str] = Field(
        default=[],
        max_length=MOST_PICTURES,
        description="The pictures, in order: paths in the workspace, or the paths GenerateImage "
        "said its pictures are kept at.",
    )
    video: str | None = Field(
        default=None, description="Instead of images: a video or GIF to take a part of."
    )
    start: str | None = Field(
        default=None, description='Where in the video to start, as "1:30" or "90".'
    )
    end: str | None = Field(default=None, description="Where in the video to stop.")
    style: Literal["slideshow", "animation"] = Field(
        default="slideshow",
        description="For images. slideshow holds each one with a slow zoom and fades to the "
        "next. animation shows them as frames, with no zoom or fade.",
    )
    seconds: float | None = Field(
        default=None,
        ge=0.02,
        le=20,
        description="How long each picture shows. 2.5 for a slideshow and 0.15 for an "
        "animation when left out.",
    )
    format: Format = Field(
        default="gif", description="gif loops and has no sound. mp4 is sharper and smaller."
    )
    width: int | None = Field(
        default=None,
        ge=64,
        le=1920,
        description="Pixels wide. 480 for a gif and 960 for an mp4 when left out.",
    )

    @field_validator("images", mode="before")
    @classmethod
    def _one_is_a_list(cls, value: Any) -> Any:
        return [value] if isinstance(value, str) else value

    @model_validator(mode="after")
    def _one_source(self) -> "MakeVideoInput":
        if bool(self.images) == bool(self.video):
            raise ValueError("Give either images or a video, and not both.")
        return self


class MakeVideoTool:
    name = "MakeVideo"
    description = (
        "Make an animated GIF or a short video and show it to the user in the chat: from "
        "pictures, as a slideshow or an animation, or from part of a video. To make one of "
        "something that has no pictures yet, make a few with GenerateImage first, if you have "
        "it, describing the same scene each time and changing what should change. It's kept "
        "outside the workspace: copy it into the project only if the user wants it there."
    )
    input_model = MakeVideoInput
    read_only = True  # its scratch folder goes, and what it makes is in Zwans's own folder

    def __init__(self, folder: Path) -> None:
        self.folder = folder  # where generated pictures are, and what this makes goes

    def read_paths(self, args: dict[str, Any]) -> list[str]:
        """The workspace's files it reads, for the policy. Zwans's own pictures aren't."""
        images = args.get("images")
        named = [*(images if isinstance(images, list) else [images]), args.get("video")]
        return [p for p in named if isinstance(p, str) and p and self._kept(p) is None]

    async def run(self, args: MakeVideoInput, ctx: ToolContext) -> ToolOutput:
        started = time.monotonic()
        scratch = f".zwans-video-{secrets.token_hex(4)}"
        made = f"{scratch}/made.{args.format}"
        await ctx.executor.run(["mkdir", "-p", scratch], timeout=PROBE_TIMEOUT)
        try:
            if args.video:
                await self._cut(args, args.video, ctx, scratch, made)
            else:
                await self._from_pictures(args, ctx, scratch, made)
            info = await probe(ctx, made)
            data = await ctx.executor.read_bytes(made)
            if len(data) > MAX_MADE_BYTES:
                raise ToolError(
                    f"It came out at {len(data) / 1_000_000:.0f} MB, too big to show. Make it "
                    "shorter or narrower, or an mp4."
                )
            length = info.duration
            sheet, times = await contact_sheet(ctx, made, scratch, 0.0, length, SHEET_FRAMES)
        finally:
            await ctx.executor.run(["rm", "-rf", scratch], timeout=PROBE_TIMEOUT)
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = slug(Path(args.video or args.images[0]).stem)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{stem}-{secrets.token_hex(2)}.{args.format}"
        (self.folder / name).write_bytes(data)
        kind = "GIF" if args.format == "gif" else "video"
        images: tuple[ImageBlock, ...] = (sheet,) if sheet is not None else ()
        seen = f" You see {len(times)} of its frames." if images else ""
        return ToolOutput(
            content=f"Made a {kind} in {time.monotonic() - started:.0f} s, shown to the user "
            f"under this call: {info.width}x{info.height}, {length:.1f} s, "
            f"{max(len(data) // 1000, 1):,} KB.{seen}\nkept at: {self.folder / name}",
            images=images,
            media=name,
        )

    def _kept(self, path: str) -> Path | None:
        """The file, when `path` is one Zwans keeps in its pictures folder."""
        try:
            file = Path(path).expanduser()
            if not file.is_absolute():
                return None
            file = file.resolve()
            return file if file.parent == self.folder.resolve() and file.is_file() else None
        except (OSError, RuntimeError):
            return None

    async def _read(self, path: str, ctx: ToolContext) -> bytes:
        kept = self._kept(path)
        try:
            data = kept.read_bytes() if kept else await ctx.executor.read_bytes(path)
        except FileNotFoundError:
            raise ToolError(f"There is no {path}.") from None
        except IsADirectoryError:
            raise ToolError(f"{path} is a folder. Name the pictures in it.") from None
        if len(data) > MAX_SOURCE_BYTES:
            raise ToolError(f"{path} is too big: {len(data) / 1_000_000:.0f} MB.")
        return data

    # -- from pictures

    async def _from_pictures(
        self, args: MakeVideoInput, ctx: ToolContext, scratch: str, made: str
    ) -> None:
        slideshow = args.style == "slideshow"
        seconds = args.seconds or (2.5 if slideshow else 0.15)
        _check_length(len(args.images) * seconds, args.format)
        if not slideshow and len(args.images) < 2:
            raise ToolError("An animation needs at least two pictures, one for each frame.")
        size: tuple[int, int] | None = None
        for n, path in enumerate(args.images):
            data = await self._read(path, ctx)
            if media_type(data) is None:
                raise ToolError(f"{path} isn't a PNG, JPEG, GIF or WebP picture.")
            source = f"{scratch}/source{n}"
            await ctx.executor.write_bytes(source, data)
            if size is None:
                size = dimensions(data)
                if size is None:
                    info = await probe(ctx, source)
                    size = (info.width, info.height)
                size = _fit(size, args.width or WIDTH[args.format])
            # A slideshow's pictures fill the frame, at twice its size so a slow zoom is
            # smooth; an animation's are shown whole.
            width, height = (2 * size[0], 2 * size[1]) if slideshow else size
            if slideshow:
                shape = f"force_original_aspect_ratio=increase,crop={width}:{height}"
            else:
                shape = (
                    f"force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
                )
            still = ["-i", f"file:{source}", "-frames:v", "1", "-update", "1"]
            still += ["-vf", f"scale={width}:{height}:{shape},setsar=1,format=rgb24"]
            await _make(ctx, [*still, f"{scratch}/p{n:03d}.png"], f"{path} couldn't be read")
        assert size is not None
        if slideshow:
            inputs: list[str] = []
            for n in range(len(args.images)):
                inputs += ["-i", f"{scratch}/p{n:03d}.png"]
            graph = slideshow_graph(len(args.images), seconds, size, FPS[args.format])
        else:
            inputs = ["-framerate", f"{1 / seconds:.4f}", "-i", f"{scratch}/p%03d.png"]
            graph = "[0:v]null[made]"
        await _encode(ctx, inputs, graph, args.format, made)

    # -- from a video

    async def _cut(
        self, args: MakeVideoInput, path: str, ctx: ToolContext, scratch: str, made: str
    ) -> None:
        if self._kept(path):
            source = f"{scratch}/source"
            await ctx.executor.write_bytes(source, await self._read(path, ctx))
        else:
            source = ctx.executor.relative(path)
        info = await probe(ctx, source)
        start = parse_time(args.start, "start") if args.start else 0.0
        end = parse_time(args.end, "end") if args.end else info.duration
        end = min(end, info.duration) if info.duration else end
        if start >= end:
            raise ToolError(
                f"Nothing between {clock(start)} and {clock(end)}: {path} is "
                f"{clock(info.duration)} long."
            )
        _check_length(end - start, args.format)
        width, height = _fit(
            (info.width, info.height), min(args.width or WIDTH[args.format], info.width)
        )
        fps = min(info.fps or FPS[args.format], FPS[args.format])
        inputs = ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", f"file:{source}"]
        graph = f"[0:v]fps={fps:.3f},scale={width}:{height}:flags=lanczos,setsar=1[made]"
        await _encode(ctx, inputs, graph, args.format, made, sound=info.sound)


def _fit(size: tuple[int, int], width: int) -> tuple[int, int]:
    """`size` made `width` wide, in the even numbers H.264 needs, and no taller than TALLEST."""
    if size[0] <= 0 or size[1] <= 0:
        raise ToolError("The first picture's size couldn't be read.")
    scale = min(width / size[0], TALLEST / size[1])
    return max(2, round(size[0] * scale / 2) * 2), max(2, round(size[1] * scale / 2) * 2)


def _check_length(seconds: float, form: Format) -> None:
    most = MOST_SECONDS[form]
    if seconds > most + 0.01:
        other = " An mp4 can be longer." if form == "gif" else ""
        raise ToolError(f"That's {seconds:.0f} s, and a {form} can be at most {most:.0f} s.{other}")


def slideshow_graph(count: int, seconds: float, size: tuple[int, int], fps: int) -> str:
    """ffmpeg's filters for a slideshow: each picture zooming slowly, in and out by turns, and
    faded into the next. One picture on its own goes in and back out, so it loops evenly."""
    fade = min(FADE, seconds / 3)
    parts = []
    for n in range(count):
        # Each but the last runs on under the fade, so that every picture gets its seconds.
        frames = max(1, round((seconds + (fade if n < count - 1 else 0)) * fps))
        if count == 1:
            zoom = f"1+{ZOOM / 2}*(1-cos(2*{math.pi:.6f}*on/{frames}))"
        elif n % 2 == 0:
            zoom = f"1+{ZOOM}*on/{frames}"
        else:
            zoom = f"1+{ZOOM}*(1-on/{frames})"
        parts.append(
            f"[{n}:v]zoompan=z='{zoom}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}"
            f":s={size[0]}x{size[1]}:fps={fps},setsar=1,format=yuv420p[v{n}]"
        )
    last = "v0"
    for n in range(1, count):
        parts.append(
            f"[{last}][v{n}]xfade=transition=fade:duration={fade:.3f}"
            f":offset={n * seconds:.3f}[x{n}]"
        )
        last = f"x{n}"
    return ";".join([*parts, f"[{last}]null[made]"])


async def _encode(
    ctx: ToolContext, inputs: list[str], graph: str, form: Format, made: str, sound: bool = False
) -> None:
    if form == "gif":
        # A palette made from this video's own colors; ffmpeg's stock one is badly banded. From
        # whole frames: stats_mode=diff leaves out colors that first show in the last one.
        graph += (
            ";[made]split[a][b];[a]palettegen=stats_mode=full[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle[out]"
        )
        output = ["-map", "[out]", "-an", "-loop", "0"]
    else:
        graph += ";[made]format=yuv420p[out]"
        output = ["-map", "[out]", "-c:v", "libx264", "-crf", "20", "-preset", "medium"]
        output += ["-movflags", "+faststart"]
        output += ["-map", "0:a:0", "-c:a", "aac"] if sound else ["-an"]
    argv = [*inputs, "-filter_complex", graph, *output, made]
    await _make(ctx, argv, "It couldn't be made")


async def _make(ctx: ToolContext, argv: list[str], problem: str) -> None:
    result = await run_ffmpeg(ctx, ["ffmpeg", "-v", "error", "-y", *argv], MAKE_TIMEOUT)
    if result.exit_code != 0:
        said = "\n".join(result.output.strip().splitlines()[-6:])
        raise ToolError(f"{problem}: {said or f'ffmpeg failed with {result.exit_code}'}")
