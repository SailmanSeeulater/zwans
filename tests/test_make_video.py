"""MakeVideo, with the real ffmpeg on small pictures."""

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from zwans.config import Config
from zwans.executor.local import LocalExecutor
from zwans.policy.engine import Permissions
from zwans.policy.rules import Decision, Policy, PolicyFile
from zwans.server.app import ServerSettings, create_app
from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.make_video import MakeVideoInput, MakeVideoTool
from zwans.tools.video import Info, probe

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg"
)


@pytest.fixture
def tool(tmp_path: Path) -> MakeVideoTool:
    """The tool, with pictures of different shapes and kinds in the workspace."""
    for name, color, size in (
        ("red.png", "red", "320x200"),
        ("green.jpg", "green", "200x320"),
        ("blue.gif", "blue", "100x100"),
    ):
        picture = ["-f", "lavfi", "-i", f"color={color}:size={size}", "-frames:v", "1", name]
        subprocess.run(["ffmpeg", "-v", "error", *picture], cwd=tmp_path, check=True)
    return MakeVideoTool(tmp_path / "home" / "pictures")


def make(tool: MakeVideoTool, ctx: ToolContext, **args: object) -> ToolOutput:
    return asyncio.run(tool.run(MakeVideoInput.model_validate(args), ctx))


def made(tool: MakeVideoTool, output: ToolOutput) -> Info:
    ctx = ToolContext(executor=LocalExecutor(tool.folder))
    return asyncio.run(probe(ctx, output.media))


def color_at(file: Path, at: float) -> str:
    """Which of red, green and blue most of the frame at `at` is."""
    argv = ["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(file), "-frames:v", "1"]
    argv += ["-vf", "scale=1:1,format=rgb24", "-f", "rawvideo", "-"]
    pixel = subprocess.run(argv, check=True, capture_output=True).stdout
    return ("red", "green", "blue")[max(range(3), key=lambda n: pixel[n])]


def test_pictures_become_a_slideshow_with_each_held_its_time(
    tool: MakeVideoTool, ctx: ToolContext, tmp_path: Path
) -> None:
    pictures = ["red.png", "green.jpg", "blue.gif"]
    output = make(tool, ctx, images=pictures, seconds=1, width=160, format="mp4")

    info = made(tool, output)
    assert (info.width, info.height, info.codec) == (160, 100, "h264")
    assert info.duration == pytest.approx(3, abs=0.1)
    file = tool.folder / output.media
    assert [color_at(file, at) for at in (0.5, 1.6, 2.6)] == ["red", "green", "blue"]
    assert len(output.images) == 1  # a few of its frames, for the model
    assert output.content.endswith(f"kept at: {file}")
    assert not list(tmp_path.glob(".zwans-video-*"))  # the scratch folder went


def test_pictures_become_an_animation_a_frame_each(tool: MakeVideoTool, ctx: ToolContext) -> None:
    pictures = ["red.png", "green.jpg", "blue.gif"]
    output = make(tool, ctx, images=pictures, style="animation", seconds=0.2, width=160)

    info = made(tool, output)
    assert (info.codec, info.width, info.height) == ("gif", 160, 100)
    assert info.duration == pytest.approx(0.6, abs=0.05)
    file = tool.folder / output.media
    assert [color_at(file, at) for at in (0, 0.35)] == ["red", "blue"]


def test_a_picture_zwans_made_is_used_where_it_is_kept(
    tool: MakeVideoTool, ctx: ToolContext, tmp_path: Path
) -> None:
    tool.folder.mkdir(parents=True)
    kept = tool.folder / "a-heron.png"
    shutil.move(tmp_path / "red.png", kept)

    output = make(tool, ctx, images=str(kept), seconds=0.5, width=160)  # one needn't be a list

    assert made(tool, output).codec == "gif"
    assert tool.read_paths({"images": [str(kept), "red.png"]}) == ["red.png"]


def test_part_of_a_video_becomes_a_gif_or_a_shorter_video_with_its_sound(
    tool: MakeVideoTool, ctx: ToolContext, tmp_path: Path
) -> None:
    clip = ["-f", "lavfi", "-i", "testsrc=duration=4:size=320x240:rate=10", "-f", "lavfi"]
    clip += ["-i", "sine=duration=4", "-c:v", "mpeg4", "-c:a", "aac", "clip.mp4"]
    subprocess.run(["ffmpeg", "-v", "error", *clip], cwd=tmp_path, check=True)

    gif = made(tool, make(tool, ctx, video="clip.mp4", start="1", end="2.5", width=160))
    assert (gif.codec, gif.width, gif.sound) == ("gif", 160, False)
    assert gif.duration == pytest.approx(1.5, abs=0.11)

    cut = made(tool, make(tool, ctx, video="clip.mp4", end="2", format="mp4"))
    assert (cut.codec, cut.width, cut.sound) == ("h264", 320, True)  # never made larger
    assert cut.duration == pytest.approx(2, abs=0.11)

    with pytest.raises(ToolError, match=r"Nothing between 0:09 and 0:04: clip.mp4 is 0:04 long"):
        make(tool, ctx, video="clip.mp4", start="9")


def test_what_cant_be_made_is_explained(
    tool: MakeVideoTool, ctx: ToolContext, tmp_path: Path
) -> None:
    (tmp_path / "notes.txt").write_text("not a picture")
    with pytest.raises(ToolError, match=r"notes.txt isn't a PNG"):
        make(tool, ctx, images=["notes.txt"])
    with pytest.raises(ToolError, match=r"There is no gone.png"):
        make(tool, ctx, images=["gone.png"])
    with pytest.raises(ToolError, match="at least two pictures"):
        make(tool, ctx, images=["red.png"], style="animation")
    with pytest.raises(ToolError, match=r"at most 30 s. An mp4 can be longer"):
        make(tool, ctx, images=["red.png"] * 10, seconds=5)
    with pytest.raises(ValidationError, match="either images or a video"):
        MakeVideoInput()
    assert not list(tmp_path.glob(".zwans-video-*"))


def test_a_rule_about_reading_a_file_covers_making_a_video_of_it(
    tool: MakeVideoTool, tmp_path: Path
) -> None:
    policy = Policy.default()
    policy.add(PolicyFile(mode="read-only", deny=["Read(secret/**)"]), "test")
    executor = LocalExecutor(tmp_path)
    permissions = Permissions(policy, lambda path: True, executor.relative, root=executor.root)

    def decision(**args: object) -> Decision:
        return permissions.check(tool, args).decision

    assert decision(images=["red.png", "secret/b.png"]) == Decision.DENY
    assert decision(video="secret/call.mp4") == Decision.DENY
    assert decision(images=["red.png"]) == Decision.ALLOW


def test_the_server_hands_out_what_was_made_and_nothing_else(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "pictures").mkdir(parents=True)
    (home / "pictures" / "a.mp4").write_bytes(b"0123456789")
    (home / "pictures" / "notes.txt").write_text("no")
    (home / "secret.png").write_bytes(b"no")
    (home / "pictures" / "link.png").symlink_to(home / "secret.png")
    client = TestClient(create_app(ServerSettings(config=Config(home=home), env={}, token="t")))
    auth = {"Authorization": "Bearer t"}

    shown = client.get("/api/media/a.mp4", headers=auth)
    assert (shown.content, shown.headers["content-type"]) == (b"0123456789", "video/mp4")
    assert client.get("/api/media/a.mp4").status_code == 401
    for name in ("notes.txt", "link.png", "gone.png", "..%2Fsecret.png"):
        assert client.get(f"/api/media/{name}", headers=auth).status_code == 404
