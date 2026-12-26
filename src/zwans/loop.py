"""The agent loop: call the model, run the tools it asks for, repeat until it stops."""

import asyncio
import re
from collections import Counter
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from zwans import attachments, planning, primary, study, syntax
from zwans.context.calls import TimedCall, context_split, counted_input
from zwans.context.compaction import Compactor
from zwans.context.truncation import fit_output
from zwans.events import (
    ContextCompacted,
    Error,
    Event,
    HookReported,
    JobFinished,
    PermissionDenied,
    PermissionRequested,
    PermissionResolved,
    PermissionReviewed,
    Steered,
    TextDelta,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
    TurnResumed,
    TurnStarted,
)
from zwans.executor import background
from zwans.executor.background import BackgroundJobs
from zwans.executor.local import LocalExecutor
from zwans.ext.hooks import Hooks, HookSpec
from zwans.ext.skills import is_hint as is_skill_hint
from zwans.followthrough import still_broken, unfinished
from zwans.goal import is_note as is_goal_note
from zwans.lsp.client import LspError
from zwans.lsp.servers import LanguageServers, ServerSpec
from zwans.lsp.watch import Stamps, changed, stamp
from zwans.messages import (
    ContentBlock,
    ImageBlock,
    Message,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)
from zwans.policy.engine import (
    Approval,
    PermissionRequest,
    Permissions,
    Verdict,
    denial_message,
)
from zwans.policy.rules import Decision
from zwans.providers.base import Provider, ProviderError, ServerBlock
from zwans.repeats import NOTE as REPEATED
from zwans.repeats import Repeats
from zwans.tools import pointers
from zwans.tools.base import Tool, ToolContext, ToolError, ToolOutput
from zwans.tools.hints import invalid_input, missing_path, workspace_root
from zwans.tools.on_demand import split
from zwans.waiting import MOVED_ON, Answered, Waiting, answers
from zwans.web import awaited, web_calls, web_results

INTERRUPTED = "Interrupted by the user before this finished."
STOPPED = "Zwans stopped before this finished, so it may or may not have run."
CUT_OFF = "[The user interrupted this reply here.]"
STEER = "The user sent this while you were working. Take it into account from here on:\n"
REFUSED = (
    "Not run: auto mode's safety reviewer refused it: {reason}. Don't try to get the same "
    "effect another way. Do the task without it, or if it can't be done without it, stop and "
    "tell the user what you'd have run and why, so they can decide."
)
LANGUAGE_SERVER = "LanguageServer"  # how starting one shows, as a call Zwans makes


async def run_turn(
    provider: Provider,
    tools: Sequence[Tool[Any]],
    messages: list[Message],
    ctx: ToolContext,
    *,
    system: str = "",
    max_steps: int = 50,
    compactor: Compactor | None = None,
    permissions: Permissions | None = None,
    hooks: Hooks | None = None,
    follow_through: int = 0,
    steer: Callable[[], list[str]] | None = None,
    left_off: Callable[[str], str | None] | None = None,
    limit: Callable[[], str | None] | None = None,
    repeat_limit: int = 0,
    servers: LanguageServers | None = None,
    wait: Callable[[Waiting], None] | None = None,
    resumed: tuple[Waiting, Approval] | None = None,
) -> AsyncIterator[Event]:
    """Run one user turn and yield events as they happen.

    With `permissions`, every tool call is checked first: it runs, waits for the user's
    approval, or comes back to the model as an error saying why it didn't run. `hooks` run
    before that check, after each call, and when the model is about to finish.

    `follow_through` is how many times a turn may send the model back when its final reply
    says what it will do next, or only shows the code, without having done it (see
    followthrough.py). 0 never does.

    `left_off` is asked about such a reply too, for work of the session's own it stopped in
    the middle of (a study): what to tell the model, or None.

    `steer` is asked after each round of tool calls, and before the turn ends, for what the
    user has sent since it started. Each is added to the conversation for the model's next
    step, and a turn about to end carries on to answer them. Background jobs in `ctx.jobs`
    that have finished are told about at the same points, the same way.

    `limit` is asked before each model call; when it gives a reason, such as a spent
    budget, the call isn't made and the turn ends with stop_reason "budget".

    `repeat_limit` is how many tool calls may repeat an earlier one in the turn, with the
    same result and nothing changed between (see repeats.py), before the turn ends with
    stop_reason "repeating". Each repeat's result says it was one. 0 never checks.

    `servers` are language servers: after a call that changes files, what they now report
    for those files is added to its result (see `language_check`).

    `wait` is given a call that needs approval when nobody is there to ask: the turn then
    ends with stop_reason "waiting" and `messages` ends in the model's calls. `resumed` is
    such a wait with its answer, and the turn goes on from there (waiting.py).

    `messages` must otherwise end with the user's message. The loop only ever appends to it: the
    model's replies, then the tool results. Earlier turns are never edited, which the API
    requires before it accepts the model's earlier thinking blocks back.
    """
    tools_by_name = {tool.name: tool for tool in tools}
    web = _WebShown()
    asked = messages[-1] if messages else None
    waited = resumed[0] if resumed is not None else None  # until its calls have run
    given = answers(*resumed) if resumed is not None else {}
    if waited is not None:
        yield TurnResumed(
            turn=(asked.turn or 0) if asked else 0,
            call_id=waited.call_id,
            name=waited.tool,
            args=waited.args,
        )
    else:
        yield TurnStarted(
            prompt=_last_user_text(messages),
            turn=(asked.turn or 0) if asked else 0,
            images=attachments.count_images(asked),
            files=attachments.listed(asked),
        )

    # Whether a tool that can change files has run this turn.
    changed = waited is not None and waited.changed
    # Files this turn wrote that don't parse, and why.
    broken: dict[str, str] = dict(waited.broken) if waited is not None else {}
    never_ran: list[str] = []  # the tools of the last calls, when none of them ran
    stop_blocks: Counter[HookSpec] = Counter()  # how often each stop hook sent the model back
    sent_back = 0  # how often follow_through has sent the model back this turn
    repeats = Repeats()
    shrunk = False  # whether a request too long for the model has been compacted this turn
    for _ in range(max_steps):
        done: dict[str, ToolResultBlock] = {}  # results from before a wait
        shown: set[str] = set()  # calls already shown, as before a wait
        if waited is not None:
            calls = [b for b in messages[-1].content if isinstance(b, ToolUseBlock)]
            done, shown = waited.done(), set(waited.shown)
            waited = None
        else:
            given = {}  # those answers were for the calls that waited: a new one may share an id
            stop = limit() if limit is not None else None
            if stop is not None:
                yield TurnEnded(stop_reason="budget", detail=stop)
                return
            model_call = TimedCall()
            streamed: list[str] = []  # the reply's text so far, kept if Ctrl+C cuts it off
            try:
                if compactor is not None:
                    for event in await compactor.maybe_compact(messages):
                        yield event
                    model_call = TimedCall()  # a summary call isn't part of this one's time
                async for item in model_call.stream(provider, system, messages, tools):
                    if isinstance(item, ServerBlock):
                        for event in web.events([item.block], permissions):
                            yield event
                        continue
                    if isinstance(item, TextDelta):
                        streamed.append(item.text)
                    yield item
            except ProviderError as exc:
                if compactor is not None and not shrunk and not streamed and too_long(str(exc)):
                    # The request outgrew the model's context before compaction thought it would
                    # (a huge tool result, or a smaller window than configured): compact now
                    # and ask again, once per turn.
                    shrunk = True
                    try:
                        events = await compactor.compact(messages)
                    except ProviderError:
                        events = []
                    for event in events:
                        yield event
                    if any(isinstance(event, ContextCompacted) for event in events):
                        continue
                yield Error(message=str(exc))
                return
            except asyncio.CancelledError:
                _keep_cut_off_reply(messages, "".join(streamed))
                raise
            response = model_call.response
            if response is None:
                yield Error(message="The model's stream ended without a response.")
                return

            yield response.usage_event()
            offered = split(tools, messages)[0]  # without the tools not loaded yet
            yield model_call.event(
                context_split(system, offered, messages, counted_input(response))
            )
            messages.append(Message(role="assistant", content=list(response.content)))
            if compactor is not None:
                compactor.observe(response, len(messages))
            for event in web.events(response.content, permissions):  # any not streamed already
                yield event
            calls = [block for block in response.content if isinstance(block, ToolUseBlock)]

            if response.stop_reason == "pause_turn" and not calls:
                # The API paused a long run of web searches. Sending the conversation back as it
                # is, ending in the paused reply, lets the model carry on where it stopped.
                continue
            if response.stop_reason != "tool_use":
                if calls:
                    # A cut-off response can hold half-written tool calls. Don't run them, but
                    # answer each one, because the API rejects a tool_use without a tool_result.
                    reason = f"Not run: the response stopped early ({response.stop_reason})."
                    skipped = ToolOutput(reason, is_error=True)
                    messages.append(_results_message(calls, {}, default=skipped))
                elif response.stop_reason == "end_turn":
                    text = "".join(b.text for b in response.content if isinstance(b, TextBlock))
                    failures = []
                    if hooks is not None:
                        failures = await hooks.stop(response.stop_reason, text, changed=changed)
                    for failure in failures:
                        yield HookReported(
                            event="stop", command=failure.spec.command, message=failure.message
                        )
                    # A hook that has used up its max_blocks is reported but lets the turn end.
                    retry = [f for f in failures if _may_block(f.spec, stop_blocks)]
                    if retry:
                        stop_blocks.update(f.spec for f in retry)
                        said = "\n\n".join(failure.message for failure in retry)
                        note = f"A stop hook says the task isn't finished yet:\n{said}"
                        messages.append(Message(role="user", content=[TextBlock(text=note)]))
                        continue
                    said_since = steer() if steer is not None else []
                    finished = finished_jobs(ctx.jobs, ctx.job_owner)
                    if said_since or finished:
                        blocks = [TextBlock(text=STEER + text) for text in said_since]
                        blocks += [TextBlock(text=note) for note, _ in finished]
                        messages.append(Message(role="user", content=list(blocks)))
                        for text in said_since:
                            yield Steered(text=text)
                        for _, told in finished:
                            yield told
                        continue
                    undone = None
                    if tools and sent_back < follow_through:
                        undone = unfinished(text, changed, never_ran) or still_broken(broken)
                    if undone is None and left_off is not None and sent_back < follow_through:
                        undone = left_off(text)
                    if undone:
                        sent_back += 1
                        yield HookReported(event="follow_through", command="", message=undone)
                        messages.append(Message(role="user", content=[TextBlock(text=undone)]))
                        continue
                yield TurnEnded(stop_reason=response.stop_reason, detail=response.stop_detail)
                return

        outputs: dict[str, ToolOutput] = {}
        never_ran = []
        waits = False  # whether the turn stops here for the person's answer
        try:
            for batch in _batches([c for c in calls if c.id not in done], tools_by_name):
                runnable: list[ToolUseBlock] = []
                for call in batch:
                    if call.id not in shown:
                        shown.add(call.id)
                        yield ToolCallRequested(call_id=call.id, name=call.name, args=call.input)
                    tool = tools_by_name.get(call.name)
                    refusal: str | None = None
                    if hooks is not None and tool is not None:
                        blocked = await hooks.pre_tool(call.name, call.input)
                        if blocked is not None:
                            yield HookReported(
                                event="pre_tool",
                                command=blocked.spec.command,
                                message=blocked.message,
                                call_id=call.id,
                            )
                            refusal = f"A pre_tool hook blocked this call: {blocked.message}"
                    if refusal is None and callable(getattr(tool, "prepare", None)):
                        assert tool is not None
                        async for step in prepare_call(permissions, tool, call, ctx):
                            if isinstance(step, str):
                                refusal = step
                            else:
                                yield step
                    if refusal is None and permissions is not None and tool is not None:
                        answered = given.get(call.id)
                        async for judged in gate(
                            permissions, tool, call, ctx, answered, can_wait=wait is not None
                        ):
                            if isinstance(judged, str):
                                refusal = judged
                            elif not isinstance(judged, PermissionRequest):
                                yield judged
                            elif wait is not None:
                                waits = True
                                waiting = _held(judged, calls, outputs, done, shown)
                                held = {c.id for c in runnable}
                                waiting.allowed = {
                                    c: a.preview for c, a in given.items() if c in held
                                }
                                waiting.changed, waiting.broken = changed, broken
                                wait(waiting)
                                yield TurnEnded(stop_reason="waiting", detail=judged.reason)
                                return
                    if refusal is None:
                        runnable.append(call)
                    else:
                        outputs[call.id] = ToolOutput(refusal, is_error=True)
                        yield ToolResult(call_id=call.id, content=refusal, is_error=True)
                watched = await _stamp_for_shell(servers, runnable, ctx)
                before = await _texts_before(servers, runnable, tools_by_name, ctx)
                unparsed = await _unparsed_before(runnable, tools_by_name, ctx, broken)
                results = await asyncio.gather(
                    *(_run_tool(tools_by_name, c, ctx) for c in runnable)
                )
                shell_changes: dict[str, list[str]] = {}
                if servers is not None and watched is not None:
                    shell_changes = await _shell_changes(
                        servers, watched, runnable, tools_by_name, ctx
                    )
                    for paths in shell_changes.values():
                        for path in paths:
                            was = servers.sources.text(path)
                            if was is not None:
                                before.setdefault(path, was)
                ran = [c for c, r in zip(runnable, results, strict=True) if not r.never_ran]
                never_ran += [c.name for c in runnable if c not in ran]
                changed = changed or any(not tools_by_name[c.name].read_only for c in ran)
                for call, output in zip(runnable, results, strict=True):
                    if hooks is not None and call.name in tools_by_name:
                        failures = await hooks.post_tool(
                            call.name, call.input, output.content, output.is_error
                        )
                        for failure in failures:
                            yield HookReported(
                                event="post_tool",
                                command=failure.spec.command,
                                message=failure.message,
                                call_id=call.id,
                            )
                        if failures:
                            notes = [f"A post_tool hook says: {f.message}" for f in failures]
                            content = "\n\n".join([output.content, *notes])
                            output = ToolOutput(
                                content,
                                is_error=output.is_error,
                                diff=output.diff,
                                images=output.images,
                                app=output.app,
                            )
                    tool = tools_by_name.get(call.name)
                    if servers is not None and tool is not None and not output.is_error:
                        async for checked in language_check(
                            servers,
                            permissions,
                            tool,
                            call,
                            output,
                            ctx,
                            shell_changes.get(call.id),
                            before,
                        ):
                            if isinstance(checked, ToolOutput):
                                output = checked
                            else:
                                yield checked
                    if tool is not None and not output.is_error:
                        output = await _parses(tool, call, output, ctx, servers, broken, unparsed)
                    if repeat_limit and tool is not None:
                        read_only = tool.read_only
                        if repeats.observe(call, output.content, output.is_error, read_only):
                            output = replace(output, content=output.content + REPEATED)
                    outputs[call.id] = output
                    untrusted = False
                    if permissions is not None:
                        untrusted = permissions.observe(call.name, output.is_error)
                    yield ToolResult(
                        call_id=call.id,
                        content=output.content,
                        is_error=output.is_error,
                        untrusted=untrusted,
                        diff=output.diff,
                        images=len(output.images),
                        media=output.media,
                        app=output.app,
                    )
        finally:
            # Also runs when Ctrl+C cancels the turn mid-tool, so the conversation stays valid
            # and the session can carry on.
            interrupted = ToolOutput(INTERRUPTED, is_error=True)
            if not waits:
                messages.append(_results_message(calls, outputs, default=interrupted, done=done))

        if len(never_ran) < len(calls):
            never_ran = []
        if awaited(messages):
            # The API is still on a web call from this turn, and takes only tool results until
            # it's done. What the user sent, and jobs that finished, wait for the next reply.
            if repeat_limit and repeats.count >= repeat_limit:
                detail = f"{repeats.count} tool calls repeated earlier ones with the same results"
                yield TurnEnded(stop_reason="repeating", detail=detail)
                return
            continue
        # What the user sent while the tools ran goes after their results, in the same message.
        said_since = steer() if steer is not None else []
        for text in said_since:
            messages[-1].content.append(TextBlock(text=STEER + text))
            yield Steered(text=text)
        # As are background jobs that finished meanwhile. Unlike the user's words, they
        # don't keep a turn that's repeating itself going.
        for note, told in finished_jobs(ctx.jobs, ctx.job_owner):
            messages[-1].content.append(TextBlock(text=note))
            yield told
        if repeat_limit and repeats.count >= repeat_limit and not said_since:
            detail = f"{repeats.count} tool calls repeated earlier ones with the same results"
            yield TurnEnded(stop_reason="repeating", detail=detail)
            return

    # A limit the agent ran into, not something that went wrong, so it ends the turn normally.
    yield TurnEnded(stop_reason="max_steps", detail=f"{max_steps} model calls without finishing")


async def gate(
    permissions: Permissions,
    tool: Tool[Any],
    call: ToolUseBlock,
    ctx: ToolContext,
    answered: Answered | None = None,
    can_wait: bool = False,
    reviewed: bool = True,
) -> AsyncIterator[Event | str | PermissionRequest]:
    """Check one call against the policy, asking the user when it says so. Yields the
    permission events, then, if the call must not run, the message for the model. Calls an
    MCP app's view makes go through it too (LiveSession.app_call).

    With `can_wait` and nobody to ask, the request itself comes last instead: the turn is to
    stop and wait for its answer. `answered` is one given to such a request. The policy is
    still checked, as it may have changed since, and an answer to a different change than
    the call would make now isn't an answer: it's asked again.

    In auto mode the reviewer (reviewer.py) looks at the mode's own questions first, and only
    what it leaves open is asked. Not with `reviewed` off, for a call the model didn't make."""
    verdict = permissions.check(tool, call.input)
    if answered is not None and answered.approval == Approval.NO:
        yield PermissionResolved(call_id=call.id, allowed=False)
        said = Verdict(Decision.ASK, answered.reason or verdict.reason)
        yield denial_message(said, Approval.NO, can_ask=True)
        return
    if verdict.decision == Decision.ALLOW:
        if answered is not None:
            yield PermissionResolved(call_id=call.id, allowed=True)
        return
    if reviewed and answered is None and permissions.reviews(verdict):
        assert permissions.reviewer is not None
        request = PermissionRequest(call.id, call.name, call.input, verdict.reason, ())
        folder = str(permissions.root or "")
        review = await permissions.reviewer.review(request, folder, permissions.tainted)
        if review.usage is not None:
            yield review.usage
        yield PermissionReviewed(call_id=call.id, decision=review.decision, reason=review.reason)
        if review.decision == "allow":
            return
        if review.decision == "refuse":
            yield PermissionDenied(call_id=call.id, reason=f"The reviewer: {review.reason}")
            yield REFUSED.format(reason=review.reason)
            return
        verdict = replace(verdict, reason=f"{verdict.reason}. The reviewer: {review.reason}")
    can_ask = permissions.approver is not None
    approval: Approval | None = None
    if verdict.decision == Decision.ASK and (can_ask or can_wait or answered is not None):
        preview = await _preview(tool, call, ctx)
        if answered is not None and answered.preview == preview:
            if answered.approval == Approval.ALWAYS:
                permissions.allow_always(verdict.rules)
            yield PermissionResolved(call_id=call.id, allowed=True)
            return
        yield PermissionRequested(
            call_id=call.id, reason=verdict.reason, rules=list(verdict.rules), preview=preview
        )
        request = PermissionRequest(
            call.id, call.name, call.input, verdict.reason, verdict.rules, preview
        )
        if not can_ask and can_wait:
            yield request
            return
        approval = await permissions.ask(request)
        yield PermissionResolved(call_id=call.id, allowed=approval != Approval.NO)
        if approval != Approval.NO:
            return
    else:
        yield PermissionDenied(call_id=call.id, reason=verdict.reason)
    yield denial_message(verdict, approval, can_ask)


class _ServerStartInput(BaseModel):
    command: str
    language: str


class _ServerStart:
    """What the policy judges before a language server starts: its command, as if Bash ran
    it, so it asks in ask mode, runs in auto mode, and a rule about the command covers it.
    The model never sees or calls it."""

    name = LANGUAGE_SERVER
    description = "Start a language server."
    input_model = _ServerStartInput
    read_only = False

    def commands(self, args: dict[str, Any]) -> list[str]:
        return [str(args.get("command", ""))]

    async def run(self, args: _ServerStartInput, ctx: ToolContext) -> ToolOutput:
        raise ToolError("Language servers are started by Zwans, not called.")


SERVER_START = _ServerStart()


# How providers say a request is longer than the model's context: Anthropic's "prompt is too
# long", OpenAI's context_length_exceeded, and the wordings of local servers.
TOO_LONG = re.compile(
    r"prompt is too long|context[_ ]length|maximum context|context window|too many tokens"
    r"|input is too long|exceeds? the (?:model's )?(?:max|context)",
    re.IGNORECASE,
)


def too_long(message: str) -> bool:
    """Whether a provider's error says the request didn't fit the model's context."""
    return TOO_LONG.search(message) is not None


# Tools that can change any file without saying which: what they changed is found by stamping
# the workspace's source files before they run (see lsp/watch.py).
SHELL_TOOLS = ("Bash", "Python")
SHELL_CHECKS = 10  # of the files a shell command changed, how many are checked at most


def _shell_call(calls: Sequence[ToolUseBlock]) -> ToolUseBlock | None:
    """The batch's first call of a shell tool that runs to the end (not in the background)."""
    for call in calls:
        if call.name in SHELL_TOOLS and not call.input.get("run_in_background"):
            return call
    return None


async def _stamp_for_shell(
    servers: LanguageServers | None, runnable: Sequence[ToolUseBlock], ctx: ToolContext
) -> tuple[frozenset[str], Stamps] | None:
    """When the batch runs a shell command whose changes the language servers should hear
    about, the suffixes they check and the stamps of those files now."""
    if servers is None or not servers.watching or _shell_call(runnable) is None:
        return None
    executor = ctx.executor
    if not isinstance(executor, LocalExecutor) or executor.root != servers.root:
        return None  # as in language_check
    suffixes = servers.suffixes()
    if not suffixes:
        return None
    stamps = await asyncio.to_thread(stamp, servers.root, suffixes)
    if stamps is None:
        servers.watching = False  # too many files to stamp before every command
        return None
    # The files' text now, to tell the errors they have from those the command brings.
    await asyncio.to_thread(servers.sources.refresh, stamps)
    return suffixes, stamps


async def _texts_before(
    servers: LanguageServers | None,
    runnable: Sequence[ToolUseBlock],
    tools_by_name: dict[str, Tool[Any]],
    ctx: ToolContext,
) -> dict[str, str]:
    """The text, before the batch runs, of the source files its file tools name, by path
    relative to the workspace: to tell the errors they have from those the edits bring."""
    executor = ctx.executor
    if servers is None or not isinstance(executor, LocalExecutor) or executor.root != servers.root:
        return {}
    texts: dict[str, str] = {}
    for call in runnable:
        tool = tools_by_name.get(call.name)
        if tool is None:
            continue
        for path in changed_paths(tool, call.input):
            if not executor.contains(path) or servers.spec_for(path) is None:
                continue
            relative = executor.relative(path)
            try:
                texts[relative] = (await executor.read_bytes(relative)).decode("utf-8", "replace")
            except (OSError, ValueError):
                continue  # a file the call creates: all its errors are new
    return texts


async def _shell_changes(
    servers: LanguageServers,
    watched: tuple[frozenset[str], Stamps],
    runnable: Sequence[ToolUseBlock],
    tools_by_name: dict[str, Tool[Any]],
    ctx: ToolContext,
) -> dict[str, list[str]]:
    """The files the batch's shell call is taken to have changed, by its call id: those that
    changed while the batch ran, less those the batch's other calls name (each of those is
    checked with its own call). With several shell calls in a batch, the first gets them."""
    suffixes, before = watched
    after = await asyncio.to_thread(stamp, servers.root, suffixes)
    shell = _shell_call(runnable)
    executor = ctx.executor
    if after is None or shell is None or not isinstance(executor, LocalExecutor):
        return {}
    named: set[str] = set()
    for call in runnable:
        tool = tools_by_name.get(call.name)
        if tool is not None:
            for path in changed_paths(tool, call.input):
                if executor.contains(path):
                    named.add(executor.relative(path))
    paths = [path for path in changed(before, after) if path not in named]
    return {shell.id: paths} if paths else {}


def changed_paths(tool: Tool[Any], args: dict[str, Any]) -> list[str]:
    """The files a call of a file tool changes: Edit's and Write's path, or the paths a tool
    that changes several names (MultiEdit, Rename)."""
    edited = getattr(tool, "edited_paths", None)
    if callable(edited):
        return [path for path in edited(args) if isinstance(path, str)]
    path = args.get("path")
    if tool.name in ("Edit", "Write") and isinstance(path, str):
        return [path]
    return []


async def _unparsed_before(
    runnable: Sequence[ToolUseBlock],
    tools_by_name: dict[str, Tool[Any]],
    ctx: ToolContext,
    broken: Mapping[str, str],
) -> frozenset[str]:
    """The files the batch's file tools name that don't parse as they are, such as a template
    or Python 2, other than those this turn broke itself."""
    found = set()
    for call in runnable:
        tool = tools_by_name.get(call.name)
        for path in changed_paths(tool, call.input) if tool is not None else ():
            if path in broken or not path.lower().endswith(syntax.CHECKED):
                continue
            try:
                text = (await ctx.executor.read_bytes(path)).decode("utf-8")
            except (OSError, ValueError):
                continue  # a new file, or not text
            if await syntax.problem(path, text):
                found.add(path)
    return frozenset(found)


async def _parses(
    tool: Tool[Any],
    call: ToolUseBlock,
    output: ToolOutput,
    ctx: ToolContext,
    servers: LanguageServers | None,
    broken: dict[str, str],
    unparsed: frozenset[str],
) -> ToolOutput:
    """The output of a call that wrote files, with what stops any of them from parsing
    (syntax.py). Keeps `broken` up to date. Left out are files a language server reads, and
    `unparsed` ones, which didn't parse before this turn touched them."""
    for path in changed_paths(tool, call.input):
        broken.pop(path, None)
        if path in unparsed or (servers is not None and servers.spec_for(path) is not None):
            continue
        try:
            text = (await ctx.executor.read_bytes(path)).decode("utf-8")
        except (OSError, ValueError):
            continue
        if wrong := await syntax.problem(path, text):
            broken[path] = wrong
            output = replace(output, content=f"{output.content}\n\n{syntax.note(path, wrong)}")
    return output


async def language_check(
    servers: LanguageServers,
    permissions: Permissions | None,
    tool: Tool[Any],
    call: ToolUseBlock,
    output: ToolOutput,
    ctx: ToolContext,
    shell_paths: Sequence[str] | None = None,
    before: Mapping[str, str] | None = None,
) -> AsyncIterator[Event | ToolOutput]:
    """After a call changed files, ask their language servers what's wrong with them now.
    The files are the ones a file tool names, or for a shell command `shell_paths`: those
    found changed after it ran (at most SHELL_CHECKS of them are checked). `before` holds
    files' text from before the batch, so errors they already had are left out.
    Yields events for each server it starts (the policy judges its command first, and it
    shows as a call Zwans made), then, when the servers report errors, the call's output with
    them added.

    A server the policy refuses, or one that would need asking with nobody to ask, isn't
    started and isn't asked about again this session."""
    executor = ctx.executor
    if not isinstance(executor, LocalExecutor) or executor.root != servers.root:
        return  # an isolated subagent's copy, or a sandbox that can't keep a server running
    named = changed_paths(tool, call.input) if shell_paths is None else shell_paths
    paths = [path for path in named if executor.contains(path)]
    if not paths:
        return
    unchecked = max(0, len(paths) - SHELL_CHECKS) if shell_paths is not None else 0
    if unchecked:
        paths = paths[:SHELL_CHECKS]
    for spec in servers.to_approve(paths):
        first = next(path for path in paths if servers.spec_for(path) == spec)
        file = servers.root / executor.relative(first)
        async for step in start_server(servers, permissions, spec, file, call, ctx):
            if not isinstance(step, str):  # why it didn't start is said once, if at all
                yield step
    notes = await servers.check(paths, output.diff, executor, before)
    if notes and unchecked:
        notes += f"\n\n(The command changed {unchecked} more files that weren't checked.)"
    if notes:
        yield replace(output, content=f"{output.content}\n\n{notes}")


async def start_server(
    servers: LanguageServers,
    permissions: Permissions | None,
    spec: ServerSpec,
    file: Path,
    call: ToolUseBlock,
    ctx: ToolContext,
) -> AsyncIterator[Event | str]:
    """Start a language server for a call, once the policy allows its command. Yields the
    events (it shows as a call Zwans made), then, when it didn't start, why.

    A server the policy refuses, or one that would need asking with nobody to ask, isn't
    started and isn't asked about again this session; that one shows nothing."""
    executor = ctx.executor
    assert isinstance(executor, LocalExecutor)
    args = {"command": spec.command_text, "language": spec.language}
    if permissions is not None:
        verdict = permissions.check(SERVER_START, args)
        unanswerable = verdict.decision == Decision.ASK and permissions.approver is None
        if verdict.decision == Decision.DENY or unanswerable:
            servers.refuse(spec)
            yield f"{spec.name} wasn't allowed to start: {verdict.reason or 'nobody to ask'}."
            return
    start = ToolUseBlock(id=f"{call.id}-lsp-{spec.name}", name=LANGUAGE_SERVER, input=args)
    yield ToolCallRequested(call_id=start.id, name=LANGUAGE_SERVER, args=args, by="zwans")
    refusal: str | None = None
    if permissions is not None:
        async for step in gate(permissions, SERVER_START, start, ctx, reviewed=False):
            if isinstance(step, str):
                refusal = step
            elif not isinstance(step, PermissionRequest):  # it isn't told it can wait
                yield step
    if refusal is not None:
        servers.refuse(spec)
        yield ToolResult(call_id=start.id, content=refusal, is_error=True)
        yield f"{spec.name} wasn't allowed to start: {refusal}"
        return
    servers.approve(spec)
    try:
        await servers.client(spec, file, executor)
    except LspError as exc:
        yield ToolResult(call_id=start.id, content=str(exc), is_error=True)
        yield str(exc)
        return
    said = f"Started {spec.name} for {spec.language} files."
    yield ToolResult(call_id=start.id, content=said)


async def prepare_call(
    permissions: Permissions | None, tool: Tool[Any], call: ToolUseBlock, ctx: ToolContext
) -> AsyncIterator[Event | str]:
    """Before the policy judges a call it can judge only once a language server has
    answered: a Rename by meaning, whose files are the ones the server's edits change. Starts
    the server the call needs, as `language_check` does, then has the tool work its edits
    out. Yields events, then, when the call can't go on, the message for the model."""
    servers = getattr(tool, "servers", None)
    needed = getattr(tool, "server_to_start", None)
    executor = ctx.executor
    if isinstance(servers, LanguageServers) and callable(needed):
        found = needed(call.input)
        if found is not None and isinstance(executor, LocalExecutor):
            spec, file = found
            async for step in start_server(servers, permissions, spec, file, call, ctx):
                yield step
                if isinstance(step, str):
                    return
    try:
        await tool.prepare(call.input, ctx)  # type: ignore[attr-defined]
    except (ToolError, OSError) as exc:
        yield str(exc)


async def _preview(tool: Tool[Any], call: ToolUseBlock, ctx: ToolContext) -> str | None:
    """The diff a file tool's call would make, so the question can show it: whether a Write
    makes a new file or replaces one, and what an Edit changes, in the file's context."""
    preview = getattr(tool, "preview", None)
    if preview is None:
        return None
    try:
        args = tool.input_model.model_validate(call.input)
        diff = await preview(args, ctx)
    except (ValidationError, ToolError, OSError):
        return None  # the call would fail too; the question shows its input instead
    return diff if isinstance(diff, str) else None


class _WebShown:
    """The web searches and fetches the API ran in this turn, shown like other tool calls.

    Providers pass each one on as it streams in, so it shows before the text that follows
    it; anything a provider didn't stream is shown from the finished reply. A paused reply
    can hold a call whose result comes in the next one.
    """

    def __init__(self) -> None:
        self.names: dict[str, str] = {}  # call id: web_search or web_fetch
        self.shown: set[tuple[str, str]] = set()  # ("call" or "result", call id)

    def events(
        self, content: Sequence[ContentBlock], permissions: Permissions | None
    ) -> list[Event]:
        events: list[Event] = []
        for call in web_calls(content):
            self.names[call.id] = call.name
            if ("call", call.id) not in self.shown:
                self.shown.add(("call", call.id))
                events.append(ToolCallRequested(call_id=call.id, name=call.name, args=call.args))
        for result in web_results(content):
            if ("result", result.call_id) in self.shown:
                continue
            self.shown.add(("result", result.call_id))
            name = self.names.get(result.call_id, "web_search")
            untrusted = permissions.observe(name, result.is_error) if permissions else False
            events.append(
                ToolResult(
                    call_id=result.call_id,
                    content=result.content,
                    is_error=result.is_error,
                    untrusted=untrusted,
                )
            )
        return events


def answer_pending_calls(messages: list[Message]) -> bool:
    """Answer tool calls left without results, as when Zwans was killed mid-tool.

    Returns whether it had to. A saved session needs this before it can continue, because
    the API rejects a tool_use without a matching tool_result.
    """
    if not messages or messages[-1].role != "assistant":
        return False
    calls = [block for block in messages[-1].content if isinstance(block, ToolUseBlock)]
    if not calls:
        return False
    messages.append(_results_message(calls, {}, default=ToolOutput(STOPPED, is_error=True)))
    return True


def let_go(messages: list[Message], waiting: Waiting) -> None:
    """Answer the calls of a turn that was waiting for the person, who has sent something
    else: the results it had, and for the rest that they weren't run."""
    calls = [block for block in messages[-1].content if isinstance(block, ToolUseBlock)]
    unrun = ToolOutput(MOVED_ON, is_error=True)
    message = _results_message(calls, {}, default=unrun, done=waiting.done())
    message.turn = messages[-1].turn
    messages.append(message)


def _keep_cut_off_reply(messages: list[Message], text: str) -> None:
    """Keep the text the model had written when Ctrl+C stopped it, so it knows what it said
    and that it was cut off. Its thinking and half-written tool calls can't be sent back."""
    text = text.rstrip()
    if text:
        note = f"{text}\n\n{CUT_OFF}"
        messages.append(Message(role="assistant", content=[TextBlock(text=note)]))


def _batches(calls: list[ToolUseBlock], tools: dict[str, Tool[Any]]) -> list[list[ToolUseBlock]]:
    """Group calls so neighbouring read-only calls run together and every other call runs alone."""
    batches: list[list[ToolUseBlock]] = []
    previous_read_only = False
    for call in calls:
        tool = tools.get(call.name)
        read_only = tool is not None and tool.read_only
        if read_only and previous_read_only:
            batches[-1].append(call)
        else:
            batches.append([call])
        previous_read_only = read_only
    return batches


def _may_block(spec: HookSpec, blocks: Counter[HookSpec]) -> bool:
    return spec.max_blocks is None or blocks[spec] < spec.max_blocks


def _results_message(
    calls: list[ToolUseBlock],
    outputs: dict[str, ToolOutput],
    default: ToolOutput,
    done: Mapping[str, ToolResultBlock] | None = None,
) -> Message:
    content: list[ContentBlock] = []
    for call in calls:
        if done is not None and call.id in done:
            content.append(done[call.id])
            continue
        output = outputs.get(call.id, default)
        result: str | list[TextBlock | ImageBlock] = output.content
        if output.images:
            result = [TextBlock(text=output.content), *output.images]
        content.append(
            ToolResultBlock(tool_use_id=call.id, content=result, is_error=output.is_error)
        )
    return Message(role="user", content=content)


def _held(
    request: PermissionRequest,
    calls: list[ToolUseBlock],
    outputs: dict[str, ToolOutput],
    done: dict[str, ToolResultBlock],
    shown: set[str],
) -> Waiting:
    """What to keep of a turn that stops to wait for `request`'s answer."""
    over = [call for call in calls if call.id in outputs or call.id in done]
    results = _results_message(over, outputs, default=ToolOutput(""), done=done)
    return Waiting(
        call_id=request.call_id,
        tool=request.tool,
        args=request.args,
        reason=request.reason,
        rules=list(request.rules),
        preview=request.preview,
        results=[block.model_dump(mode="json") for block in results.content],
        shown=sorted(shown),
    )


def finished_jobs(jobs: BackgroundJobs | None, owner: str = "") -> list[tuple[str, JobFinished]]:
    """For each background job `owner` started that has finished since the model was last
    told, the note that tells it and the event that says so. Each is then counted as told."""
    if jobs is None:
        return []
    return [
        (
            background.note(job),
            JobFinished(job=job.id, command=job.command, exit_code=job.process.returncode),
        )
        for job in jobs.take_finished(owner)
    ]


def _last_user_text(messages: list[Message]) -> str:
    if not messages:
        return ""
    return user_text(messages[-1])


def user_text(message: Message) -> str:
    """What the user wrote in a message, without the notes Zwans adds (planning.py)."""
    return "".join(
        block.text
        for block in message.content
        if isinstance(block, TextBlock)
        and not planning.is_note(block.text)
        and not primary.is_note(block.text)
        and not attachments.is_note(block.text)
        and not background.is_note(block.text)
        and not is_goal_note(block.text)
        and not is_skill_hint(block.text)
        and not pointers.is_note(block.text)
        and not study.is_note(block.text)
    )


async def _run_tool(
    tools: dict[str, Tool[Any]], call: ToolUseBlock, ctx: ToolContext
) -> ToolOutput:
    """Run one tool call. Every expected failure goes back to the model as an error result."""
    tool = tools.get(call.name)
    if tool is None:
        return ToolOutput(content=f"Unknown tool: {call.name}", is_error=True, never_ran=True)
    try:
        args = tool.input_model.model_validate(call.input)
    except ValidationError as exc:
        why = invalid_input(tool, call.input, exc, tools)
        return ToolOutput(content=why, is_error=True, never_ran=True)
    try:
        # Which call this is, so what its command prints can be shown under it as it runs.
        output = await tool.run(args, replace(ctx, call_id=call.id))
    except ToolError as exc:
        return ToolOutput(content=str(exc), is_error=True)
    except OSError as exc:  # missing file, permission denied, path outside the workspace, ...
        return ToolOutput(content=_describe_os_error(exc, ctx), is_error=True)
    except ValueError as exc:
        if "null byte" not in str(exc) and "null character" not in str(exc):
            raise
        why = "The arguments hold a null character, which no command or path can."
        return ToolOutput(content=why, is_error=True)
    return await fit_output(output, call.id, ctx.executor)


def _describe_os_error(exc: OSError, ctx: ToolContext) -> str:
    message = exc.strerror or str(exc)
    if not exc.filename:
        return message
    if isinstance(exc, FileNotFoundError):
        # Say where the file may be instead: a guessed path is the usual reason.
        root = workspace_root(ctx)
        missing = Path(str(exc.filename))
        hint = missing_path(root, missing) if root is not None else ""
        if root is not None and hint:
            shown = missing.relative_to(root).as_posix()
            return f"No such file or folder: {shown}. {hint}"
    return f"{message}: {exc.filename}"
