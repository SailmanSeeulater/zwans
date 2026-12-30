"""The server's HTTP and WebSocket API, and the web UI's files.

Every /api route except /api/health needs the server's token, as `Authorization: Bearer
<token>`. A WebSocket sends it as its first message, {"type": "auth", "token": "..."},
because browsers can't set headers on one and a token in the URL would end up in logs.

/api/sessions/{id}/events is a session's WebSocket. After the token, the server sends the
session's status, then {"type": "backlog", "events": [...]} with everything so far, then
each new event as it happens, plus a fresh status whenever the session starts or stops
running or waits for an answer. A client may send:

    {"type": "prompt", "text": "..."}     (while a turn runs, steers it instead)
    {"type": "approve", "call_id": "...", "answer": "once" | "always" | "no"}
    {"type": "interrupt"}
    {"type": "typing"}                    (a message is being written: get a local model ready)
    {"type": "loop", "argument": "until pytest -q"}   (/loop: work until a check passes)
    {"type": "goal", "argument": "..."}   (/goal: an objective, pause, resume, clear, rounds <n>)
    {"type": "study", "argument": "..."}  (/study: a topic to learn properly)
    {"type": "study_keep"}                (keep what it learned as a guide for later sessions)
    {"type": "follow_stop"}               (stop following its pull request, or put the end away)
    {"type": "budget", "dollars": "2"}    (the spending cap; "off" clears it)
    {"type": "plan", "on": true, "task": "..."}   (plan mode; the task is optional)
    {"type": "go"}                        (approve the plan: plan mode off, carry it out)
    {"type": "mode", "mode": "auto"}      (read-only, ask or auto, from the next call on)
    {"type": "agent", "name": "reviewer"} (work as that agent type; null for none)
    {"type": "compact"}                   (/compact: summarize the older messages now)
    {"type": "job_stop", "job": "bg1"}    (stop a background job; the model hears at its next
                                           step or turn, and no turn starts for it)

Beside the events, and never saved or in the backlog, the server sends what commands print
while they run (server/activity.py): {"type": "command_output", "call_id", "command",
"text"} for a Bash call, then {"type": "command_done", "call_id", "exit_code", "timed_out"};
and {"type": "job_output", "job", "text", "replace"} for a background job. Right after the
status, a client is sent one job_output per job with "replace": true and the end of its
output so far; the status lists the jobs.

GET /api/sessions/{id}/environment says where a session runs: its folder, git branch,
sandbox and network, model, mode, MCP servers and tools.

/api/sessions/{id}/terminal is a WebSocket to the person's own shell in the session's folder
(server/terminal.py), authorized as the events one is; the auth message may carry "cols" and
"rows". Output and input are binary frames. The server sends {"type": "started", "shell",
"cwd"} on each attach, then the recent output, and {"type": "exit", "code"} when the shell
exits. A client may send {"type": "resize", "cols", "rows"} and {"type": "restart"}. Closing
the socket leaves the shell running until the session closes.

An MCP app's view (mcp/apps.py) calls its server through POST /api/sessions/{id}/apps/call
and /apps/read, which answer with the server's result.

POST /api/sessions/{id}/mcp/login starts signing in to an MCP server (mcp/oauth.py) and
answers with the page to open; /mcp/login/done answers once that's over.

A request the session can't take gets {"type": "server_error", "message": "..."} back, to
that client only.
"""

import asyncio
import base64
import binascii
import contextlib
import dataclasses
import json
import os
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import anyio
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.types import Scope
from starlette.websockets import WebSocketDisconnect

from zwans import (
    __version__,
    attachments,
    copies,
    machine,
    races,
    replay,
    shipping,
    transcript,
    usage,
)
from zwans import demo as zwans_demo
from zwans.attachments import AttachmentError
from zwans.checkpoints import CheckpointError, YoursError
from zwans.config import ConfigError
from zwans.copies import CopyError, NoWorkspace
from zwans.executor.background import JobError
from zwans.executor.docker import DockerError
from zwans.executor.local import OutsideWorkspaceError
from zwans.ext.agents import agent_folders, find_agents
from zwans.following import (
    DEFAULT_BUDGET,
    DEFAULT_EVERY,
    DEFAULT_ROUNDS,
    FollowSpec,
)
from zwans.goal import GoalError
from zwans.images import ImageError, image_block, media_type
from zwans.mcp.client import McpError
from zwans.messages import ContentBlock, ImageBlock, ToolResultBlock
from zwans.policy.rules import Mode, PolicyError
from zwans.providers.catalog import canonical, list_all, pick_local, register_prices, resolve
from zwans.pull_branch import FollowError
from zwans.races import RaceError
from zwans.redo import RedoError
from zwans.room import AgentSpec, RoomError
from zwans.runtime import is_chat
from zwans.server import evals
from zwans.server.live import (
    Busy,
    HubSettings,
    LiveSession,
    Message,
    NeedsTrust,
    RewindError,
    SessionHub,
)
from zwans.server.rooms import MAX_TURNS, LiveRoom, RoomHub
from zwans.server.rooms import act as act_in_room
from zwans.server.terminal import BUSY, Sink, Terminal
from zwans.store import SessionError, SessionInfo, SessionStore
from zwans.waiting import AnsweredElsewhere

AUTH_TIMEOUT = 10.0  # seconds a WebSocket has to send the token
CLOSE_UNAUTHORIZED = 4401
CLOSE_NOT_FOUND = 4404
CLOSE_REFUSED = 4403
CLOSE_TOO_MANY = 4429
MAX_PROMPT_IMAGES = 5  # per message; each is up to 3.75 MB, so about 25 MB of base64
MAX_SHOWN_IMAGE_BYTES = 20_000_000  # a picture in the workspace that a reply shows
SHOWN_MEDIA = {  # what's served from Zwans's pictures folder
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
}

NO_UI = """<!doctype html><meta charset="utf-8"><title>Zwans</title>
<p>The Zwans server is running, but the web UI isn't built. Build it with
<code>npm ci &amp;&amp; npm run build</code> in <code>web/</code>, then restart
<code>zwans serve</code>. If Zwans is installed with <code>uv tool install</code>, reinstall
it after the build: <code>uv tool install --reinstall .</code></p>"""


@dataclass
class ServerSettings(HubSettings):
    token: str = ""
    reports: Path = Path("evals/reports")
    web_dir: Path | None = None  # the built UI (web/out); None serves a note instead
    dev_origin: str | None = None  # a `next dev` server allowed to call the API
    # Whether the person may open a terminal for a session: a shell as them, outside any
    # sandbox. `zwans serve` turns it off when it listens beyond this machine.
    terminal: bool = True


class NewSession(BaseModel):
    workspace: str = ""
    mode: Mode | None = None
    model: str | None = None
    demo: bool = False  # the scripted replay in a copy of the demo project; ignores the rest
    chat: bool = False  # a conversation with no folder and no tools; takes only the model


class NewRace(BaseModel):
    workspace: str
    prompt: str
    models: list[str]
    mode: Mode | None = None
    budget: float | None = None  # dollars, between both models
    agents: list[str | None] = []  # the agent type each side works as; none when left out
    check: str = ""  # a command run in each side's copy once its turn ends, to judge it


class Ship(BaseModel):
    branch: str
    title: str
    body: str = ""
    push: bool = True
    pull_request: bool = True
    files: list[str] | None = None  # what to commit; only the agent's files when left out
    seen: str = ""  # GET /git's, so a file that changed since stops it


class Follow(BaseModel):
    number: int | None = None  # the current branch's pull request when left out
    rounds: int = DEFAULT_ROUNDS
    budget: float = DEFAULT_BUDGET
    every: float = DEFAULT_EVERY
    check: str = ""


class KeepResult(BaseModel):
    session_id: str


class ChooseModel(BaseModel):
    name: str


class MarkSession(BaseModel):
    name: str | None = None  # "" gives back the title from the first prompt
    pinned: bool | None = None


class RewindTo(BaseModel):
    turn: int  # the turn to undo, with every turn after it
    overwrite: bool = False  # take the person's changes to the same files too


class ForkAt(BaseModel):
    turn: int | None = None  # the last turn to keep; the session's last when left out
    files: bool = True  # put the files back as they were after it, when it's an earlier one


class ImportSession(BaseModel):
    data: dict[str, Any]  # what GET /sessions/{id}/export gave
    workspace: str | None = None  # where it works here; the folder it worked in by default


class AppCall(BaseModel):
    """A tool call from an MCP app's view, to a tool on its own server (mcp/apps.py)."""

    server: str
    name: str
    arguments: dict[str, Any] = {}


class AppRead(BaseModel):
    server: str
    uri: str


class McpLogin(BaseModel):
    server: str


class OpenSession(BaseModel):
    mode: Mode | None = None


class NewRoom(BaseModel):
    topic: str
    agents: list[AgentSpec]
    turns: int = Field(default=6, ge=0, le=MAX_TURNS)  # to run at once; 0 waits for the user
    budget: float | None = Field(default=None, ge=0)


def create_app(settings: ServerSettings) -> FastAPI:
    hub = SessionHub(settings)
    rooms = RoomHub(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if hub.terminals is not None:  # the person's shells first: they go quickest
            await hub.terminals.close_all()
        await rooms.close_all()
        await hub.close_all()

    app = FastAPI(
        title="Zwans", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.state.hub = hub
    app.state.rooms = rooms
    if settings.dev_origin:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[settings.dev_origin],
            allow_methods=["*"],
            allow_headers=["Authorization", "Content-Type"],
        )

    def valid(token: str | None) -> bool:
        return token is not None and secrets.compare_digest(token, settings.token)

    def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not valid(token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong token.")

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    @api.get("/sessions")
    async def list_sessions() -> dict[str, Any]:
        def recent() -> list[SessionInfo]:
            store = SessionStore(settings.config.home / "sessions.db")
            try:
                return store.recent(100)
            finally:
                store.close()

        # Only the reading is done in a thread. What's open is asked for here, on the loop
        # that opens and closes it: from a thread, it could change halfway through.
        saved = await asyncio.to_thread(recent)
        return {
            "live": [live.status(commands=False) for live in hub.live.values()],
            "saved": [
                {
                    "id": info.id,
                    "title": info.label,
                    "named": bool(info.name),
                    "pinned": info.pinned,
                    "workspace": info.workspace,
                    "model": info.model,
                    "turns": info.turns,
                    "updated_at": info.updated_at,
                    "dollars": float(info.usage.get("dollars", 0.0)),
                    "live": info.id in hub.live,
                    "waiting": info.waiting is not None,  # for an answer (waiting.py)
                    "chat": is_chat(info.workspace, settings.config.home),
                }
                for info in saved
            ],
        }

    @api.post("/sessions", status_code=status.HTTP_201_CREATED)
    async def create_session(body: NewSession) -> Message:
        try:
            if body.demo:
                live = await hub.demo(body.mode)
            elif body.chat:
                live = await hub.chat(body.model)
            elif not body.workspace:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a folder to work in.")
            else:
                live = await hub.create(Path(body.workspace).expanduser(), body.mode, body.model)
        except (FileNotFoundError, ConfigError, PolicyError, DockerError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return live.status()

    @api.post("/races", status_code=status.HTTP_201_CREATED)
    async def start_race(body: NewRace) -> dict[str, Any]:
        """One task, given to two models at once, each in its own copy of the folder."""
        try:
            race = await hub.race(
                Path(body.workspace).expanduser(),
                body.prompt,
                body.models,
                body.mode,
                body.budget,
                body.agents,
                body.check,
            )
        except (FileNotFoundError, RaceError, ConfigError, PolicyError, DockerError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return hub.race_status(race)

    @api.get("/agents")
    def list_agents(workspace: str = "") -> dict[str, Any]:
        """The agent types a session in `workspace` could work as, for a race's sides."""
        home = settings.config.home
        folder = Path(workspace).expanduser().resolve() if workspace.strip() else home
        found = find_agents(agent_folders(folder, home, settings.config.builtin_agents))
        return {
            "agents": [
                {"name": agent.name, "description": agent.description, "model": agent.model}
                for agent in found
                if agent.primary
            ]
        }

    @api.get("/races")
    def list_races() -> dict[str, Any]:
        return {"races": [hub.race_status(race) for race in races.recent(settings.config.home)]}

    @api.get("/races/{race_id}")
    def get_race(race_id: str) -> dict[str, Any]:
        try:
            return hub.race_status(races.load(settings.config.home, race_id))
        except RaceError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    @api.post("/races/{race_id}/keep")
    async def keep_race(race_id: str, body: KeepResult) -> dict[str, Any]:
        """Copy one model's result back into the folder the race was started from."""
        try:
            kept = await hub.keep_race(race_id, body.session_id)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except (RaceError, SessionError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return {"kept": [{"status": c.status, "path": c.path} for c in kept]}

    @api.post("/races/{race_id}/check")
    async def check_race(race_id: str) -> dict[str, Any]:
        """Run the race's check again in both copies, as after a side was given more turns."""
        try:
            race = await hub.check_race(race_id)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except (RaceError, SessionError, DockerError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return hub.race_status(race)

    @api.post("/sessions/{session_id}/open")
    async def open_session(session_id: str, body: OpenSession | None = None) -> Message:
        try:
            live = await hub.resume(session_id, body.mode if body else None)
        except SessionError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        except (ConfigError, PolicyError, DockerError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return live.status()

    @api.get("/sessions/{session_id}")
    async def get_session(session_id: str) -> Message:
        return _live(hub, session_id).status()  # on the loop, as above

    @api.get("/sessions/{session_id}/request")
    def last_request(session_id: str) -> dict[str, Any]:
        """The body of the last request this session sent to the model, as the API got it.
        Null before the first call. It never holds the credential, which the client sends."""
        provider = _live(hub, session_id).opened.session.provider
        request = getattr(provider, "last_request", None)
        return {"request": json.loads(json.dumps(request, default=str)) if request else None}

    @api.post("/sessions/{session_id}/attachments", status_code=status.HTTP_201_CREATED)
    async def attach(session_id: str, request: Request, name: str = "file") -> dict[str, Any]:
        """A file to send with the next message, as the request's body. It's saved in the
        workspace under .zwans/attachments/; the reply says where, what it is, and whether
        it will go inside the message or be named by its path (attachments.py)."""
        live = _live(hub, session_id)
        too_big = HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"{attachments.clean_name(name)} is too big: files can be at most "
            f"{attachments.shown_size(attachments.MAX_FILE_BYTES)}.",
        )
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > attachments.MAX_FILE_BYTES:
            raise too_big
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > attachments.MAX_FILE_BYTES:
                raise too_big
        root, chat = live.opened.executor.root, live.opened.chat
        try:
            saved = await anyio.to_thread.run_sync(
                lambda: attachments.save(root, name, bytes(data), chat)
            )
        except AttachmentError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return dataclasses.asdict(saved)

    @api.get("/sessions/{session_id}/results/{call_id}/images/{number}")
    def result_image(session_id: str, call_id: str, number: int) -> Response:
        """A picture that came back with a tool's result, for the web UI to show under the
        call. Only while the conversation still holds it: compaction can drop it."""
        image = _result_image(_live(hub, session_id).opened.session.messages, call_id, number)
        if image is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That picture isn't kept any more.")
        return Response(
            base64.b64decode(image.source.data),
            media_type=image.source.media_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @api.get("/media/{name}")
    def kept_media(name: str) -> Response:
        """A picture, GIF or video a tool made, from Zwans's own pictures folder."""
        folder = (settings.config.home / "pictures").resolve()
        file = (folder / name).resolve()
        kind = SHOWN_MEDIA.get(file.suffix.lower())
        if file.parent != folder or kind is None or not file.is_file():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "That isn't kept any more.")
        headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
        return FileResponse(file, media_type=kind, headers=headers)

    @api.get("/sessions/{session_id}/image")
    async def workspace_image(session_id: str, path: str) -> Response:
        """A picture in the workspace, as a reply names it in Markdown (![plot](plot.png)).
        Only PNG, JPEG, GIF and WebP, told by their bytes, are served."""
        executor = _live(hub, session_id).opened.executor
        try:
            file = executor.resolve(path)
            data = await anyio.to_thread.run_sync(file.read_bytes)
        except (OutsideWorkspaceError, OSError) as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such picture.") from exc
        kind = media_type(data)
        if kind is None or len(data) > MAX_SHOWN_IMAGE_BYTES:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "That isn't a picture that can be shown."
            )
        return Response(data, media_type=kind, headers={"Cache-Control": "no-store"})

    @api.post("/sessions/{session_id}/apps/call")
    async def app_call(session_id: str, body: AppCall) -> Message:
        """A view's tools/call. Waits while the policy asks the user, so the view gets the
        result, or the refusal, as an MCP CallToolResult."""
        return await _live(hub, session_id).app_call(body.server, body.name, body.arguments)

    @api.post("/sessions/{session_id}/apps/read")
    async def app_read(session_id: str, body: AppRead) -> Message:
        """A view's resources/read, from its own server."""
        try:
            return await _live(hub, session_id).app_read(body.server, body.uri)
        except McpError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @api.post("/sessions/{session_id}/mcp/login")
    async def mcp_login(session_id: str, body: McpLogin) -> dict[str, Any]:
        """Start signing in to an MCP server: the page to open, or null when it's done
        already."""
        try:
            return {"url": await _live(hub, session_id).mcp_login(body.server)}
        except McpError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @api.post("/sessions/{session_id}/mcp/login/done")
    async def mcp_login_done(session_id: str, body: McpLogin) -> dict[str, Any]:
        """Answers once the person has signed in, or says why they couldn't."""
        try:
            await _live(hub, session_id).mcp_login_done(body.server)
        except McpError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
        return {"ok": True}

    @api.post("/sessions/{session_id}/model")
    async def set_model(session_id: str, body: ChooseModel) -> Message:
        """Switch the session's model, for its next turns. Async so it runs on the event
        loop's thread: the session's SQLite connection only works on the thread that made it,
        and a plain `def` route runs in a worker thread."""
        live = _live(hub, session_id)
        try:
            live.set_model(body.name)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except ConfigError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return live.status()

    @api.get("/models")
    async def models(provider: str | None = None) -> dict[str, Any]:
        """The models each provider offers. Local servers are asked what they have; remote
        ones only when `provider` names them."""
        try:
            listings = await list_all(settings.config, settings.env, only=provider)
        except ConfigError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        found: dict[str, Any] = {"providers": [dataclasses.asdict(listing) for listing in listings]}
        if provider is None:
            # With the whole list goes the computer it would run on, and which to use here.
            here = machine.detect()
            found["machine"] = {**dataclasses.asdict(here), "summary": here.summary}
            found["pick"] = dataclasses.asdict(pick_local(listings, here))
        return found

    @api.get("/sessions/{session_id}/turns")
    async def undoable_turns(session_id: str) -> dict[str, Any]:
        """The turns that can be undone, newest first, each with the files it changed."""
        live = _live(hub, session_id)
        return {"turns": await live.undoable_turns(), "problem": live.undo_problem()}

    @api.get("/sessions/{session_id}/replay", response_class=HTMLResponse)
    def session_replay(session_id: str) -> HTMLResponse:
        """The session as one HTML file that plays it back, to share: open or not."""
        home = settings.config.home
        store = SessionStore(home / "sessions.db")
        try:
            info = store.get(session_id)
        except SessionError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        finally:
            store.close()
        page = replay.build(
            transcript.read(home / "transcripts" / f"{info.id}.jsonl"),
            title=info.label,
            model=info.model,
            workspace=races.project_of(home, info.workspace),
            created_at=info.created_at,
            home=str(Path.home()),
        )
        name = replay.filename(info.id)
        return HTMLResponse(page, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @api.get("/sessions/{session_id}/git")
    async def session_git(session_id: str) -> dict[str, Any]:
        """The project's branch and remote, with a branch, title and body to ship with."""
        return await _live(hub, session_id).git()

    @api.get("/sessions/{session_id}/environment")
    async def session_environment(session_id: str) -> dict[str, Any]:
        """Where the session runs and with what, for the activity panel."""
        return await _live(hub, session_id).environment()

    @api.post("/sessions/{session_id}/ship")
    async def session_ship(session_id: str, body: Ship) -> dict[str, Any]:
        """Commit what the session changed on a branch, then push it and open a PR."""
        try:
            shipped = await _live(hub, session_id).ship(
                body.branch,
                body.title,
                body.body,
                body.push,
                body.pull_request,
                body.files,
                body.seen,
            )
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except shipping.ShipError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return shipped.as_json()

    @api.post("/sessions/{session_id}/follow")
    async def session_follow(session_id: str, body: Follow) -> Message:
        """Follow a pull request: fix what CI and reviewers find, and push it."""
        live = _live(hub, session_id)
        spec = FollowSpec(body.rounds, body.budget, body.every, body.check)
        try:
            await live.follow(body.number, spec)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except FollowError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return live.status()

    @api.get("/sessions/{session_id}/changes")
    async def session_changes(session_id: str) -> dict[str, Any]:
        """What the session has changed so far, with the diff, for the Changes panel."""
        return await _live(hub, session_id).changes()

    @api.get("/sessions/{session_id}/undoing/{turn}")
    async def undoing(session_id: str, turn: int) -> dict[str, Any]:
        """What undoing a turn, and every turn after it, would do to the files now."""
        try:
            return await _live(hub, session_id).undoing(turn)
        except CheckpointError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    @api.post("/sessions/{session_id}/rewind")
    async def rewind(session_id: str, body: RewindTo) -> dict[str, Any]:
        """Undo a turn and every turn after it: what they did to the files is taken back, and
        the conversation ends just before it. Clients then reconnect to the session."""
        _live(hub, session_id)
        try:
            rewound = await hub.rewind(session_id, body.turn, body.overwrite)
        except (Busy, YoursError) as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except RewindError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        except (SessionError, ConfigError, PolicyError, DockerError) as exc:
            # The files went back, but the session couldn't be reopened.
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc
        return {
            "status": rewound.live.status(),
            "undone": [{"status": c.status, "path": c.path} for c in rewound.undone],
            "draft": rewound.draft,
        }

    @api.post("/sessions/{session_id}/redo")
    async def redo_turn(session_id: str) -> dict[str, Any]:
        """Bring back what the last undo took: its files and turns. Clients then reconnect."""
        _live(hub, session_id)
        try:
            reopened, redone = await hub.redo(session_id)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except RedoError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        except (SessionError, ConfigError, PolicyError, DockerError) as exc:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, str(exc)) from exc
        return {
            "status": reopened.status(),
            "turn": redone.undone.turn,
            "redone": [{"status": c.status, "path": c.path} for c in redone.changes],
        }

    @api.post("/sessions/{session_id}/fork", status_code=status.HTTP_201_CREATED)
    async def fork_session(session_id: str, body: ForkAt) -> dict[str, Any]:
        """A new session with this one's conversation up to a turn, opened. Open or not."""
        try:
            live, forked = await hub.fork(session_id, body.turn, body.files)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except (CopyError, SessionError, ConfigError, PolicyError, DockerError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return {
            "status": live.status(),
            "turn": forked.turn,
            "put_back": forked.put_back,
            "changes": [{"status": c.status, "path": c.path} for c in forked.changes],
        }

    @api.get("/sessions/{session_id}/export")
    def export_session(session_id: str) -> JSONResponse:
        """The session as a portable JSON file, to import elsewhere: open or not."""
        try:
            record = copies.export(settings.config, session_id)
        except SessionError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        name = copies.filename(record["session"]["id"])
        return JSONResponse(
            record, headers={"Content-Disposition": f'attachment; filename="{name}"'}
        )

    @api.post("/sessions/import", status_code=status.HTTP_201_CREATED)
    def import_session(body: ImportSession) -> dict[str, Any]:
        """A new session from an export. A 409 says its folder isn't here: choose one."""
        workspace = Path(body.workspace).expanduser() if body.workspace else None
        try:
            info = copies.import_session(settings.config, body.data, workspace)
        except NoWorkspace as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except CopyError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return {"id": info.id, "title": info.label, "turns": info.turns}

    @api.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def close_session(session_id: str) -> None:
        _live(hub, session_id)
        await hub.close(session_id)

    @api.delete("/sessions/{session_id}/saved", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_session(session_id: str) -> None:
        """Delete a session for good, open or not: the conversation, its transcript and the
        tool output kept for it. Files it changed stay as they are."""
        try:
            await hub.delete(session_id)
        except Busy as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        except SessionError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    @api.patch("/sessions/{session_id}/saved", status_code=status.HTTP_204_NO_CONTENT)
    async def mark_session(session_id: str, body: MarkSession) -> None:
        """Rename or pin a session, open or not. Async, for the open session it tells."""
        try:
            hub.mark(session_id, name=body.name, pinned=body.pinned)
        except SessionError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    @api.get("/usage")
    def usage_over_time() -> dict[str, Any]:
        """Tokens and dollars by day, week, month and year, in this machine's timezone."""
        register_prices(settings.config)  # the config's, known before any session opens
        calls = usage.read_calls(settings.config.home)
        return usage.summarize(calls, datetime.now().astimezone())

    @api.get("/demo")
    def demo_prompts() -> dict[str, Any]:
        """What the home screen needs before anything is started: what the demo's turns
        are scripted for, the model a new session gets, and why that model can't be used yet
        if it can't."""
        problem = _credential_problem(settings)
        return {
            "prompts": list(zwans_demo.PROMPTS),
            "note": zwans_demo.NOTE,
            "has_credential": problem is None,  # whether one is set; it may still be refused
            "credential_problem": problem,
            "model": canonical(settings.config.model),  # what a new session starts with
        }

    @api.get("/evals")
    def list_runs() -> list[dict[str, Any]]:
        return evals.list_runs(settings.reports)

    @api.get("/evals/leaderboard")
    def leaderboard() -> list[dict[str, Any]]:
        return evals.leaderboard(settings.reports)

    @api.get("/evals/compare")
    def compare_runs(a: str, b: str) -> dict[str, Any]:
        try:
            return evals.compare_runs(settings.reports, a, b)
        except evals.ReportNotFound as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No report is named {exc}.") from exc

    @api.get("/evals/{name}")
    def get_run(name: str) -> dict[str, Any]:
        try:
            return evals.get_run(settings.reports, name)
        except evals.ReportNotFound as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No report is named {exc}.") from exc

    @api.get("/evals/{name}/transcripts/{file}")
    def get_transcript(name: str, file: str) -> list[dict[str, Any]]:
        try:
            return evals.get_transcript(settings.reports, name, file)
        except evals.ReportNotFound as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No transcript {exc}") from exc

    @api.get("/rooms")
    def list_rooms() -> dict[str, Any]:
        return {"saved": rooms.saved()}

    @api.post("/rooms", status_code=status.HTTP_201_CREATED)
    async def create_room(body: NewRoom) -> Message:
        """A room of agents, each on its own model, that starts talking about the topic."""
        try:
            live = await rooms.create(body.topic, body.agents, body.turns, body.budget)
        except RoomError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
        return live.status()

    @api.post("/rooms/{room_id}/open")
    async def open_room(room_id: str) -> Message:
        try:
            live = await rooms.open(room_id)
        except RoomError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        return live.status()

    @api.get("/rooms/{room_id}")
    def get_room(room_id: str) -> Message:
        return _live_room(rooms, room_id).status()

    @api.delete("/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def close_room(room_id: str) -> None:
        _live_room(rooms, room_id)
        await rooms.close(room_id)

    app.include_router(api)

    async def authorized(ws: WebSocket) -> dict[str, Any] | None:
        """Accept the socket if it comes from the UI's own page and its first message carries
        the token, and return that message; close it otherwise."""
        if not _same_origin(ws, settings.dev_origin):
            await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            return None
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), AUTH_TIMEOUT)
        except (TimeoutError, WebSocketDisconnect, ValueError):
            first = None
        if not (isinstance(first, dict) and first.get("type") == "auth") or not valid(
            first.get("token")
        ):
            await ws.close(code=CLOSE_UNAUTHORIZED)
            return None
        return first

    @app.websocket("/api/rooms/{room_id}/events")
    async def room_events(ws: WebSocket, room_id: str) -> None:
        if await authorized(ws) is None:
            return
        live = rooms.live.get(room_id)
        if live is None:
            await ws.close(code=CLOSE_NOT_FOUND, reason="That room isn't open.")
            return
        queue = live.subscribe()
        try:
            await ws.send_json(live.status())
            async with anyio.create_task_group() as tasks:

                async def send() -> None:
                    try:
                        await _send(ws, queue)
                    except (WebSocketDisconnect, RuntimeError):
                        pass
                    finally:
                        tasks.cancel_scope.cancel()

                tasks.start_soon(send)
                await _listen_in_room(ws, live, queue)
                tasks.cancel_scope.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            live.unsubscribe(queue)

    @app.websocket("/api/sessions/{session_id}/events")
    async def session_events(ws: WebSocket, session_id: str) -> None:
        if await authorized(ws) is None:
            return
        live = hub.live.get(session_id)
        if live is None:
            await ws.close(code=CLOSE_NOT_FOUND, reason="That session isn't open.")
            return
        # The end of each background job's output, taken just before subscribing, with no
        # await between, so no piece of it is both in these and sent after them.
        replays = live.activity.replays(live.opened.session.ctx.jobs)
        backlog, queue = live.subscribe()
        try:
            await ws.send_json(live.status())
            for job_output in replays:
                await ws.send_json(job_output)
            await ws.send_json({"type": "backlog", "events": backlog})
            async with anyio.create_task_group() as tasks:

                async def send() -> None:
                    try:
                        await _send(ws, queue)
                    except (WebSocketDisconnect, RuntimeError):
                        pass  # the client went away mid-send
                    finally:
                        tasks.cancel_scope.cancel()

                tasks.start_soon(send)
                await _listen(ws, live, queue)
                tasks.cancel_scope.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            live.unsubscribe(queue)

    @app.websocket("/api/sessions/{session_id}/terminal")
    async def session_terminal(ws: WebSocket, session_id: str) -> None:
        first = await authorized(ws)
        if first is None:
            return
        live = hub.live.get(session_id)
        if live is None:
            await ws.close(code=CLOSE_NOT_FOUND, reason="That session isn't open.")
            return
        problem = live.terminal_problem()
        if problem is not None or hub.terminals is None:
            await ws.close(code=CLOSE_REFUSED, reason=problem or "Terminals are off.")
            return
        terminals = hub.terminals
        terminal = terminals.get(session_id, live.opened.executor.root)
        terminal.resize(first.get("cols"), first.get("rows"))
        if not await terminal.ensure_started(terminals.has_room):
            await ws.close(code=CLOSE_TOO_MANY, reason="Too many terminals are open.")
            return
        sink = terminal.attach()
        try:
            async with anyio.create_task_group() as tasks:

                async def send() -> None:
                    try:
                        await _send_terminal(ws, terminal, sink)
                    except (WebSocketDisconnect, RuntimeError):
                        pass  # the page went away mid-send
                    finally:
                        tasks.cancel_scope.cancel()

                tasks.start_soon(send)
                await _type_into(ws, terminal, sink, terminals.has_room)
                tasks.cancel_scope.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            terminal.detach(sink)  # the shell runs on, for the next page to attach

    if settings.web_dir is not None and settings.web_dir.is_dir():
        app.mount("/", WebUI(directory=settings.web_dir, html=True), name="web")
    else:

        @app.get("/", response_class=HTMLResponse)
        def no_ui() -> str:
            return NO_UI

    return app


class WebUI(StaticFiles):
    """The built UI. Its scripts and styles are named by their contents, so those can be kept
    for good; everything else is asked about each time, so an updated Zwans shows its new UI
    and not the one the browser kept."""

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        hashed = scope["path"].startswith("/_next/static/")
        keep = "public, max-age=31536000, immutable" if hashed else "no-cache"
        response.headers["Cache-Control"] = keep
        return response


def _credential_problem(settings: ServerSettings) -> str | None:
    """Why the configured model can't be used yet, or None when the key it needs is set."""
    try:
        resolve(settings.config.model, settings.config, settings.env)
    except ConfigError as exc:
        return str(exc)
    return None


def _live(hub: SessionHub, session_id: str) -> LiveSession:
    live = hub.live.get(session_id)
    if live is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That session isn't open.")
    return live


def _live_room(rooms: RoomHub, room_id: str) -> LiveRoom:
    live = rooms.live.get(room_id)
    if live is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That room isn't open.")
    return live


async def _listen_in_room(ws: WebSocket, live: LiveRoom, replies: asyncio.Queue[Message]) -> None:
    with contextlib.suppress(WebSocketDisconnect):
        while True:
            try:
                message = await ws.receive_json()
            except ValueError:
                replies.put_nowait({"type": "server_error", "message": "That wasn't JSON."})
                continue
            problem = act_in_room(live, message if isinstance(message, dict) else {})
            if problem:
                replies.put_nowait({"type": "server_error", "message": problem})


def _same_origin(ws: WebSocket, dev_origin: str | None) -> bool:
    """A page on another site can open a WebSocket to localhost; it still needs the token,
    but there's no reason to let it try. Clients that aren't browsers send no Origin."""
    origin = ws.headers.get("origin")
    if origin is None or origin == dev_origin:
        return True
    return urlsplit(origin).netloc == ws.headers.get("host")


async def _send(ws: WebSocket, queue: asyncio.Queue[Message]) -> None:
    while True:
        await ws.send_json(await queue.get())


async def _send_terminal(ws: WebSocket, terminal: Terminal, sink: Sink) -> None:
    """What the shell prints, as binary frames, and news of it, as JSON, until the session
    closes."""
    while True:
        item = await sink.get()
        if item is None:  # the session has closed, and the terminal with it
            await ws.close()
            return
        if isinstance(item, bytes):
            await ws.send_bytes(item)
            terminal.drained()
        else:
            await ws.send_json(item)


async def _type_into(
    ws: WebSocket, terminal: Terminal, sink: Sink, has_room: Callable[[], bool]
) -> None:
    """What the page sends: keys as binary frames, a resize, a restart or a
    command to put at the prompt as JSON. Replies go
    through the page's sink, so only one task ever writes to the socket."""
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        data = message.get("bytes")
        if data is not None:
            terminal.write(data)
            continue
        try:
            control = json.loads(message.get("text") or "")
        except ValueError:
            continue
        kind = control.get("type") if isinstance(control, dict) else None
        if kind == "resize":
            terminal.resize(control.get("cols"), control.get("rows"))
        elif kind == "type":
            problem = terminal.type_command(control.get("text"))
            sink.put({"type": "typed", "problem": problem, "busy": problem == BUSY})
        elif kind == "restart" and not await terminal.restart(has_room):
            sink.put({"type": "exit", "code": None})  # no room for another: it stays stopped


async def _listen(ws: WebSocket, live: LiveSession, replies: asyncio.Queue[Message]) -> None:
    """Act on what the client sends. Replies go through its queue, so only one task ever
    writes to the socket."""
    with contextlib.suppress(WebSocketDisconnect):
        while True:
            try:
                message = await ws.receive_json()
            except ValueError:
                replies.put_nowait({"type": "server_error", "message": "That wasn't JSON."})
                continue
            problem = _act(live, message if isinstance(message, dict) else {})
            if isinstance(problem, dict):
                replies.put_nowait(problem)
            elif problem:
                replies.put_nowait({"type": "server_error", "message": problem})


def _act(live: LiveSession, message: dict[str, Any]) -> str | Message | None:
    """Do what a client asked. Returns why not, when it can't: a message to show, or one
    asking a question, such as whether to trust a project's command."""
    kind = message.get("type")
    if kind == "prompt":
        text = str(message.get("text", "")).strip()
        try:
            images = _images(message.get("images"))
            attached = _attached(live, message.get("files"))
        except (ImageError, AttachmentError) as exc:
            return str(exc)
        if not text and not images and not attached:
            return "The prompt is empty."
        if not text:
            text = "What do you see in this image?" if not attached else "Have a look at these."
        try:
            live.prompt(text, images, attached, said=text)
        except Busy as exc:
            return str(exc)
    elif kind == "typing":
        if live.opened.config.warm_up and not live.running:
            live.opened.session.warm()
    elif kind == "loop":
        try:
            live.loop(str(message.get("argument", "")))
        except (Busy, ValueError) as exc:
            return str(exc)
    elif kind == "goal":
        try:
            live.goal(str(message.get("argument", "")))
        except (Busy, GoalError) as exc:
            return str(exc)
    elif kind == "study":
        try:
            live.study(str(message.get("argument", "")))
        except (Busy, ValueError) as exc:
            return str(exc)
    elif kind == "study_keep":
        try:
            live.keep_study()
        except ValueError as exc:
            return str(exc)
    elif kind == "command":
        name = str(message.get("name", ""))
        argument = str(message.get("argument", ""))
        try:
            live.command(name, argument, trusted=message.get("trust") is True)
        except NeedsTrust as exc:
            return {
                "type": "command_needs_trust",
                "name": name,
                "argument": argument,
                "check": exc.command.check,
                "runs": exc.command.runs,  # its check and the commands in its text
                # Where it is in the project, which is all a reader needs to find it.
                "path": f".zwans/commands/{exc.command.path.name}",
            }
        except (Busy, ValueError) as exc:
            return str(exc)
    elif kind == "plan":
        try:
            live.plan(message.get("on") is True, str(message.get("task", "")).strip())
        except Busy as exc:
            return str(exc)
    elif kind == "agent":
        try:
            chosen = message.get("name")
            live.set_agent(str(chosen) if chosen else None)
        except (Busy, ConfigError) as exc:
            return str(exc)
    elif kind == "mode":
        try:
            live.set_mode(str(message.get("mode", "")))
        except ValueError as exc:
            return str(exc)
    elif kind == "compact":
        try:
            live.compact()
        except (Busy, ValueError) as exc:
            return str(exc)
    elif kind == "go":
        try:
            live.go()
        except Busy as exc:
            return str(exc)
    elif kind == "budget":
        try:
            live.set_budget(str(message.get("dollars", "")))
        except ValueError:
            return f"{message.get('dollars')} isn't an amount: try 2, $0.50 or off."
    elif kind == "approve":
        try:
            if not live.answer(str(message.get("call_id", "")), str(message.get("answer", ""))):
                return "Nothing is waiting for that answer."
        except AnsweredElsewhere as exc:
            return str(exc)
    elif kind == "answer":
        if not live.answer_question(str(message.get("text", ""))):
            return "No question is waiting for an answer."
    elif kind == "interrupt":
        live.interrupt()
    elif kind == "follow_stop":
        live.stop_following()
    elif kind == "aside":
        try:
            live.aside(str(message.get("id", "")), str(message.get("text", "")))
        except (Busy, ValueError) as exc:
            return str(exc)
    elif kind == "aside_stop":
        live.stop_aside(str(message.get("id", "")))
    elif kind == "job_stop":
        try:
            live.stop_job(str(message.get("job", "")))
        except JobError as exc:
            return str(exc)
    else:
        return f"Unknown message type: {kind!r}"
    return None


def _attached(live: LiveSession, value: object) -> list[ContentBlock]:
    """The files uploaded for a prompt, given as the paths the upload answered with.
    Raises AttachmentError."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(path, str) for path in value):
        raise AttachmentError("files must be a list of the paths the uploads gave.")
    return attachments.blocks(live.opened.executor.root, value, live.opened.chat)


def _result_image(messages: list[Any], call_id: str, number: int) -> ImageBlock | None:
    """The `number`th picture (from 0) in the result of the call `call_id`."""
    for message in reversed(messages):
        for block in message.content:
            if isinstance(block, ToolResultBlock) and block.tool_use_id == call_id:
                if isinstance(block.content, str):
                    return None
                found = [b for b in block.content if isinstance(b, ImageBlock)]
                return found[number] if 0 <= number < len(found) else None
    return None


def _images(value: object) -> list[ImageBlock]:
    """The images sent with a prompt, as [{"name", "data"}] with base64 data, checked as
    the terminal checks an @image: by their bytes, not their names. Raises ImageError."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise ImageError("images must be a list.")
    if len(value) > MAX_PROMPT_IMAGES:
        raise ImageError(f"A message can carry at most {MAX_PROMPT_IMAGES} images.")
    blocks = []
    for number, item in enumerate(value, start=1):
        item = item if isinstance(item, dict) else {}
        name = str(item.get("name") or f"image {number}")
        try:
            data = base64.b64decode(str(item.get("data", "")), validate=True)
        except binascii.Error as exc:
            raise ImageError(f"{name} isn't base64.") from exc
        blocks.append(image_block(data, name))
    return blocks
