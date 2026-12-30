"""Decides, before each tool call, whether it runs, asks the user first, or is refused.

The verdict depends on the rules, the mode, and whether untrusted content (a file, a command's
output, a web page) is already in the conversation, since that content may carry instructions
planted for the model. A refusal goes back to the model as a tool error that says why.
"""

import asyncio
import glob
import itertools
import posixpath
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from zwans.policy.classify import Action, Kind, analyze
from zwans.policy.rules import (
    FILE_CHANGE_TOOLS,
    SEARCH_TOOLS,
    Decision,
    Policy,
    Rule,
    normalize,
    strictest,
)

# Tools whose output comes from outside: files, programs, the web. Instructions inside it
# are data, not the user's.
# A subagent's report (Task) is made from what it read, so it counts too.
UNTRUSTED_OUTPUT = frozenset(
    {
        "Read",
        "Video",
        "MakeVideo",
        "Logs",
        "Database",
        "Packages",
        "Http",
        "Browser",
        "Profile",
        "Data",
        "Chart",
        "ImageDiff",
        "GitHub",
        "Study",  # a guide, or findings, made from what strangers wrote
        "Imports",
        "OpenAPI",
        "History",
        "Bisect",
        "Env",
        "Audit",
        "Ports",
        "Containers",
        "CI",
        "Grep",
        "Bash",
        "BashOutput",
        "Diagnostics",
        "RunTests",
        "Python",
        "Docs",
        "Outline",
        "References",
        "ShowChanges",
        "web_search",
        "web_fetch",
        "WebSearch",
        "WebFetch",
        "ImageSearch",
        "Skill",
        "Task",
    }
)
MCP_PREFIX = "mcp__"
# What parts a command's words, or sits next to a path in one: --output=x, @x, 'x', host:x.
NOT_IN_PATHS = re.compile(r"[\s\"'`=@:,;|&<>(){}]+")
WINDOWS = sys.platform == "win32"
# How a Windows path begins: C:/ or, in the shells that come from Unix, /c/ or /mnt/c/.
DRIVE = re.compile(r"^(?:[a-z]:|(?:/mnt)?/[a-z](?=/|$))", re.IGNORECASE)
MAX_GLOB_NAMES = 1000  # the files of a command's glob looked at for links out of the workspace
MAX_ALWAYS = 5  # files a call may change and still be offered "always", which names each one


class Approval(StrEnum):
    ONCE = "once"
    ALWAYS = "always"  # also allow the same call for the rest of the session
    NO = "no"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str = ""
    # Rules that would allow this exact call, which "always" adds for the session.
    rules: tuple[str, ...] = ()
    # Whether auto mode's reviewer may answer this question (reviewer.py). Only when it comes
    # from the mode, or from untrusted content having been read: what a rule asks about, and
    # what leads out of the workspace through a link, is always the person's to answer.
    reviewable: bool = False


@dataclass(frozen=True)
class PermissionRequest:
    call_id: str
    tool: str
    args: dict[str, Any]
    reason: str
    rules: tuple[str, ...]
    # What an Edit or Write would change, as a unified diff against the file as it is now
    # (from /dev/null for a new file). None when there's nothing to show or it can't be read.
    preview: str | None = None


# From the most to the least careful.
STRICTNESS = ("read-only", "ask", "auto")
# Tools an agent's list needn't name: loading the tools it does name, and what Zwans does
# itself, such as starting a language server.
ALWAYS_OFFERED = frozenset({"ToolSearch", "LanguageServer"})


class Approver(Protocol):
    def __call__(self, request: PermissionRequest) -> Awaitable[Approval]: ...


class ReviewerLike(Protocol):
    """Auto mode's reviewer (reviewer.py), which answers some questions for the person."""

    def ready(self) -> bool: ...

    async def review(self, request: PermissionRequest, workspace: str, tainted: bool) -> Any: ...


class _ToolLike(Protocol):
    name: str
    read_only: bool


@dataclass
class _Reader:
    name: str = "Read"
    read_only: bool = True


_READER = _Reader()


def names_private_place(word: str, root: Path | None) -> bool:
    """Whether a word of a call names your home folder, anything hidden in it (~/.ssh, ~/.aws,
    ~/.zwans) or your keychains, or a folder or pattern that takes them in. Told from the
    spelling alone, so it says yes to some harmless ones: that costs a question."""
    if WINDOWS:
        word = word.replace("\\", "/")
    word = re.sub(
        r"^(~\w*|\$HOME|\$?USERPROFILE|%USERPROFILE%)(?=/|$)",
        lambda _: Path.home().as_posix(),
        word,
        flags=re.IGNORECASE if WINDOWS else 0,
    )
    project = _parts(root.as_posix()) if root is not None else ()
    # A leading slash is enough on Windows too: C:/Users comes here as /Users, without the
    # drive, which NOT_IN_PATHS parts from it.
    if not (word.startswith("/") or Path(word).is_absolute()):
        if root is None:
            return False
        word = f"{root.as_posix()}/{word}"
    named = _parts(word)
    for home in {_parts(Path.home().as_posix()), _parts(Path.home().resolve().as_posix())}:
        if project and named[: len(project)] == project and home[: len(project)] != project:
            continue  # in the project, which doesn't hold your home, even if it's hidden there
        if not _meet(home, named):
            continue
        rest = named[len(home) :]
        if not rest or rest[0][0] in ".*?[" or _meet(("library", "keychains"), rest):
            return True
    return False


def _meet(place: tuple[str, ...], named: tuple[str, ...]) -> bool:
    """Whether what's named, a pattern perhaps, is the place, something in it or around it."""
    return all(fnmatchcase(at, spelled) for at, spelled in zip(place, named, strict=False))


def _parts(path: str) -> tuple[str, ...]:
    """A path's folders, without `.` and `..`, in one case: on a Mac /users is /Users. On
    Windows it's without the drive as well, since a command's path may have lost it."""
    if WINDOWS:
        path = DRIVE.sub("", path.replace("\\", "/"))
    return tuple(part for part in posixpath.normpath(path).casefold().split("/") if part)


@dataclass
class Permissions:
    policy: Policy
    inside: Callable[[str], bool]  # whether a path is inside the workspace
    relative: Callable[[str], str]  # a path relative to the workspace root; raises if outside
    approver: Approver | None = None  # None: nobody can answer, so asking means refusing
    # The workspace folder, to see which files a command's globs name. None: globs aren't
    # looked up, and only their text is judged.
    root: Path | None = None
    tainted: bool = False  # untrusted content has been read in this session
    # Commands run in a sandbox with no network that can write only inside the workspace and
    # the temporary folders (the executor's `sealed`). What a command could reach is then
    # bounded whatever it turns out to do, so auto mode doesn't ask about the ones it can't
    # classify or that use the network: the first can do no more than the code auto mode
    # already runs, and the second simply fail. Rules still apply, as do the questions about
    # .git/ and .zwans/, whose contents run later, outside the sandbox. It covers commands
    # only: a tool that works from Zwans's own process (WebFetch, an MCP server) isn't in it.
    sealed: bool = False
    session_rules: list[Rule] = field(default_factory=list)  # added by "always"
    # Plan mode (planning.py): judged as read-only mode, and no allow rule widens it.
    planning: bool = False
    # The session's agent (primary.py): the tools it may use (None for all), the mode it asks
    # for, which only ever makes the policy's stricter, and its name, for the reasons given.
    agent_tools: frozenset[str] | None = None
    agent_mode: str | None = None
    agent_name: str = ""
    # For a subagent held to a stricter mode (held_to): the agent whose mode it is, and the
    # session's own permissions, which it keeps in step with.
    mode_from: str = ""
    above: "Permissions | None" = field(default=None, repr=False)
    # Looks at auto mode's own questions before the person does. None: they're all asked.
    reviewer: ReviewerLike | None = None
    # One question at a time, since subagents running together can each need one.
    _asking: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def mode(self) -> str:
        """The mode calls are judged by: the policy's, or read-only while planning."""
        if self.planning:
            return "read-only"
        if self.agent_mode in STRICTNESS and self.policy.mode in STRICTNESS:
            return min(self.policy.mode, str(self.agent_mode), key=STRICTNESS.index)
        return self.policy.mode

    def held_to(self, mode: str | None, name: str) -> "Permissions":
        """These, for a subagent whose file asks for `mode`: the stricter of that and what
        the session's agent asks for. An "always" answered there still counts for the whole
        session, as does what it reads, and plan mode turned on meanwhile holds it too."""
        asked = [m for m in (self.agent_mode, mode) if m in STRICTNESS]
        if mode not in STRICTNESS or min(asked, key=STRICTNESS.index) == self.agent_mode:
            return self
        return replace(self, agent_mode=mode, mode_from=name, above=self)

    @property
    def _strict(self) -> str:
        """Why read-only mode refused something, as the end of a reason."""
        if self.planning:
            return "Zwans is in plan mode, so nothing changes until the user approves the plan"
        if self.agent_mode == "read-only" and self.policy.mode != "read-only":
            return f"the {self.mode_from or self.agent_name} agent works in read-only mode"
        return "Zwans is in read-only mode"

    def check(self, tool: _ToolLike, args: dict[str, Any]) -> Verdict:
        if self.above is not None:
            self.planning = self.above.planning
            self.tainted |= self.above.tainted
        # A tool most of whose calls change nothing (Study, but for keeping a guide).
        only_reads = getattr(tool, "only_reads", None)
        if callable(only_reads) and only_reads(args):
            tool = _Reader(tool.name)
        if self.agent_tools is not None and tool.name not in self.agent_tools | ALWAYS_OFFERED:
            return Verdict(
                Decision.DENY,
                f"The {self.agent_name} agent doesn't use {tool.name}; the user can switch "
                "agents with /agent",
            )
        commands = getattr(tool, "commands", None)
        host = getattr(tool, "host", None)
        # Several files a call changes (MultiEdit, Rename) or reads (ImageDiff), each judged
        # as that tool on that path.
        edited = getattr(tool, "edited_paths", None) or getattr(tool, "read_paths", None)
        if tool.name == "Bash" and isinstance(args.get("command"), str):
            verdict = self._check_command(args["command"])
        elif callable(commands):
            # A tool that runs programs (Diagnostics, RunTests) is judged by each command it
            # would run, exactly as if Bash ran it, so the rules about commands cover it too.
            verdict = _combine([self._check_command(command) for command in commands(args)])
        elif callable(host) and (reached := host(args)) is not None:
            # None: this call reaches no host (OpenAPI reading a file), so it's judged below.
            verdict = self._check_network(tool, str(reached))
        elif callable(edited):
            # A tool that changes several files (MultiEdit, Rename): each is judged as an
            # Edit of it would be, and one refusal refuses the call.
            paths: Sequence[str | None] = edited(args) or [None]
            verdict = _combine([self._check_tool(tool, path) for path in paths])
            if len(paths) > MAX_ALWAYS:
                verdict = replace(verdict, rules=())
        else:
            path = args.get("path")
            verdict = self._check_tool(tool, path if isinstance(path, str) else None)
        # A file it reads to make another (PDF's source) is judged as Read would judge it.
        sources = getattr(tool, "source_paths", None)
        if callable(sources) and (read := sources(args)):
            verdict = _combine([verdict, *(self._check_tool(_READER, path) for path in read)])
        if verdict.reviewable and self._names_a_covered_file(args):
            verdict = replace(verdict, reviewable=False)
        # Read-only mode asks nothing, so what an ask rule covers is refused there too.
        if verdict.decision == Decision.ASK and self.mode == "read-only":
            return Verdict(Decision.DENY, f"{verdict.reason}, and {self._strict}")
        return verdict

    def reviews(self, verdict: Verdict) -> bool:
        """Whether the reviewer is to look at this question before anyone is asked."""
        return (
            self.reviewer is not None
            and self.mode == "auto"
            and verdict.decision == Decision.ASK
            and verdict.reviewable
            and self.reviewer.ready()
        )

    async def ask(self, request: PermissionRequest) -> Approval:
        if self.approver is None:
            return Approval.NO
        async with self._asking:
            approval = await self.approver(request)
        if approval == Approval.ALWAYS:
            self.allow_always(request.rules)
        return approval

    def allow_always(self, rules: Sequence[str]) -> None:
        """Allow what these rules cover for the rest of the session."""
        self.session_rules.extend(Rule.parse(rule, "this session") for rule in rules)

    def observe(self, tool_name: str, is_error: bool) -> bool:
        """Note a tool's result. Returns whether its output is untrusted."""
        untrusted = tool_name in UNTRUSTED_OUTPUT or tool_name.startswith(MCP_PREFIX)
        if untrusted and not is_error:
            self.tainted = True
            if self.above is not None:
                self.above.tainted = True
        return untrusted

    # -- file and other tools

    def _check_tool(self, tool: _ToolLike, path: str | None) -> Verdict:
        relative = None
        if path is not None:
            try:
                relative = self.relative(path)
            except OSError:
                relative = None  # outside the workspace: the executor refuses it anyway
        # A Grep through a folder that holds covered files is judged like reading them.
        searching = tool.name in SEARCH_TOOLS
        matched = self._match(tool.name, _matches_path(relative, folder=searching))
        what = f"{tool.name} {relative}" if relative else tool.name
        # An MCP tool reaches whatever its server does, so after untrusted content it's
        # judged like a network command: it could carry what was read somewhere else.
        mcp = tool.name.startswith(MCP_PREFIX)
        effect = "can change things outside the workspace" if mcp else "changes files"
        if matched is not None:
            decision, rule = matched
            if decision != Decision.ALLOW:
                return Verdict(
                    decision, f"{what} matches the {decision} rule {rule} ({rule.source})"
                )
            verdict = Verdict(Decision.ALLOW)
        elif tool.read_only:
            return Verdict(Decision.ALLOW)
        elif self.mode == "read-only":
            return Verdict(Decision.DENY, f"{what} {effect}, and {self._strict}")
        elif self.mode == "ask" or tool.name not in FILE_CHANGE_TOOLS:
            verdict = Verdict(Decision.ASK, f"{what} {effect}", reviewable=True)
        else:
            verdict = Verdict(Decision.ALLOW)
        after = self.policy.after_untrusted.network if mcp else self.policy.after_untrusted.write
        if self.tainted and strictest(after, verdict.decision) != verdict.decision:
            reason = f"{what} {effect} after untrusted content was read"
            # Files only ask here when the person's own policy says so.
            verdict = Verdict(after, reason, reviewable=mcp)
        # An allow rule from "always" would be overruled by the untrusted content, so it isn't
        # offered then.
        if verdict.decision == Decision.ASK and not (self.tainted and after != Decision.ALLOW):
            always = f"{tool.name}({relative})" if relative else tool.name
            return replace(verdict, rules=(always,))
        return verdict

    # -- tools that send a request out

    def _check_network(self, tool: _ToolLike, host: str) -> Verdict:
        """A tool that sends a request to `host` (WebFetch, WebSearch), judged like a command
        that uses the network. Its rules name hosts: WebFetch(docs.python.org) or
        WebFetch(*.python.org), and WebFetch alone for every host."""
        what = f"{tool.name} {host}" if host else tool.name

        def matches(rule: Rule) -> bool:
            return rule.pattern is None or (bool(host) and fnmatchcase(host, rule.pattern))

        matched = self._match(tool.name, matches)
        if matched is not None:
            decision, rule = matched
            if decision != Decision.ALLOW:
                return Verdict(
                    decision, f"{what} matches the {decision} rule {rule} ({rule.source})"
                )
            verdict = Verdict(Decision.ALLOW)
        elif self.mode == "read-only":
            return Verdict(Decision.DENY, f"{what} uses the network, and {self._strict}")
        else:
            verdict = Verdict(Decision.ASK, f"{what} uses the network", reviewable=True)
        # What was read could be sent out in the address or the search itself.
        after = self.policy.after_untrusted.network
        if self.tainted and strictest(after, verdict.decision) != verdict.decision:
            reason = f"{what} uses the network after untrusted content was read"
            verdict = Verdict(after, reason, reviewable=True)
        if verdict.decision == Decision.ASK and not (self.tainted and after != Decision.ALLOW):
            always = f"{tool.name}({host})" if host else tool.name
            return replace(verdict, rules=(always,))
        return verdict

    # -- Bash

    def _check_command(self, command: str) -> Verdict:
        return _combine([self._check_action(action) for action in analyze(command, self.inside)])

    def _check_action(self, action: Action) -> Verdict:
        shown = f"`{_brief(action.display)}`"
        # File rules apply to the files a command names, as they do to the file tools.
        by_file = self._check_files(action, shown)
        texts = {action.command, action.display, action.bare}
        matched = self._match(
            "Bash",
            lambda rule: any(rule.matches_command(t) for t in texts if t),
            allows=lambda rule: _allows(rule, action),
        )
        by_rule = None
        if matched is not None and matched[0] != Decision.ALLOW:
            decision, rule = matched
            reason = f"{shown} matches the {decision} rule {rule} ({rule.source})"
            by_rule = Verdict(decision, reason)
        # Deny wins over ask, whichever kind of rule says it. A file rule that asks wins over
        # any allow rule, so "always" couldn't help and isn't offered.
        found = [v for v in (by_file, by_rule) if v is not None]
        if found:
            worst = strictest(*(v.decision for v in found))
            return next(v for v in found if v.decision == worst)
        verdict = Verdict(Decision.ALLOW) if matched is not None else self._by_mode(action, shown)
        after = self._after_untrusted(action.kind) if self.tainted else None
        if after is not None and strictest(after, verdict.decision) != verdict.decision:
            what = "uses the network" if action.kind == Kind.NETWORK else "changes files"
            reason = f"{shown} {what} after untrusted content was read"
            # Changing files only asks here when the person's own policy says so.
            verdict = Verdict(after, reason, reviewable=action.kind == Kind.NETWORK)
        # After untrusted content, an allow rule from "always" would be overruled for this kind
        # of command, so it isn't offered.
        # Nor when the command's text doesn't show what runs, so no rule could say.
        lasting = (after is None or after == Decision.ALLOW) and not action.opaque
        if verdict.decision == Decision.ASK and lasting:
            return replace(verdict, rules=(_exact_rule(action.display),))
        return verdict

    def _after_untrusted(self, kind: Kind) -> Decision | None:
        """What the policy says about this kind of command once untrusted content is read."""
        if kind == Kind.NETWORK:
            after = self.policy.after_untrusted.network
            # Asking guards against what was read being sent out, and nothing leaves a
            # sealed sandbox. A policy that refuses outright is still obeyed.
            return None if self.sealed and after == Decision.ASK else after
        if kind == Kind.WRITE:
            return self.policy.after_untrusted.write
        return None

    def _check_files(self, action: Action, shown: str) -> Verdict | None:
        """The strictest file rule, other than allow, for the files a command names."""
        found: list[Verdict] = []
        for verb, paths in (("writes", action.writes), ("reads", action.reads)):
            for path in paths:
                if self._leaves_by_link(path):
                    # `cat notes` where notes links to ~/.aws/credentials. No rule can say.
                    reason = f"{shown} {verb} {path}, which leads outside the workspace"
                    found.append(Verdict(Decision.ASK, f"{reason} through a symbolic link"))
                    continue
                relative = self._rule_path(path)
                matched = self._match_file(verb, relative)
                if matched is not None and matched[0] != Decision.ALLOW:
                    decision, rule = matched
                    reason = f"{shown} {verb} {relative}, which matches the {decision} rule {rule}"
                    found.append(Verdict(decision, f"{reason} ({rule.source})"))
        if not found:
            return None
        worst = strictest(*(v.decision for v in found))
        return next(v for v in found if v.decision == worst)

    def _names_a_covered_file(self, value: Any) -> bool:
        """Whether any text in a call names a file that a deny or ask rule covers, or a link
        out of the workspace, or a private place of yours (`names_private_place`), whatever
        the call does with it. `curl -o .git/config` is judged
        by its network use, as nothing says curl writes there: the person can see that it
        does, and the reviewer isn't to be the one to decide."""
        if isinstance(value, dict):
            return any(self._names_a_covered_file(part) for part in value.values())
        if isinstance(value, list):
            return any(self._names_a_covered_file(part) for part in value)
        if not isinstance(value, str):
            return False
        for word in set(NOT_IN_PATHS.split(re.sub(r"\$\{(HOME|USERPROFILE)\}", r"$\1", value))):
            if not word:
                continue
            word = re.sub("^/+", "/", word)  # a URL's //host/path, or a path spelled so
            if self._leaves_by_link(word) or names_private_place(word, self.root):
                return True
            path = self._rule_path(word)
            # The whole project holds .git/, so naming it says nothing about writing there.
            for verb in ("reads",) if path == "." else ("reads", "writes"):
                matched = self._match_file(verb, path)
                if matched is not None and matched[0] != Decision.ALLOW:
                    return True
        return False

    def _match_file(self, verb: str, path: str) -> tuple[Decision, Rule] | None:
        # A folder counts as the files in it: writing to it (rm -rf .git) changes them, and
        # reading it may read them all (grep -r KEY secrets, cp -r secrets /tmp, mv secrets x).
        tool = "Write" if verb == "writes" else "Read"
        return self._match(tool, lambda rule: rule.may_cover(path, folder=True))

    def _leaves_by_link(self, path: str) -> bool:
        """Whether a path that looks like it's in the workspace leads out of it through a
        symbolic link, which a cloned project can bring with it."""
        parts = PurePosixPath(path).parts
        if not parts or parts[0] in ("/", "~") or path.startswith("~") or ".." in parts:
            return False  # outside on its face, which the classifier judges
        try:
            if not self.inside(path):
                return True
        except (OSError, ValueError):  # too long, or not a name at all: there's no such link
            return False
        if self.root is None or not any(c in path for c in "*?["):
            return False
        # A glob counts as the files it names now: `cat docs/*` may name such a link. `**`
        # is taken as `*` here, which keeps the look-up quick.
        names = itertools.islice(glob.iglob(path, root_dir=self.root), MAX_GLOB_NAMES)
        return any(not self.inside(name) for name in names)

    def _rule_path(self, path: str) -> str:
        """A path from a command as file rules see it: relative to the workspace root."""
        try:
            return self.relative(path)
        except (OSError, ValueError):
            return normalize(path)  # outside the workspace, such as /tmp

    def _by_mode(self, action: Action, shown: str) -> Verdict:
        what = {
            Kind.READ: "only reads",
            Kind.WRITE: "changes files",
            Kind.EXECUTE: "runs code",
            Kind.NETWORK: "uses the network",
            Kind.UNKNOWN: action.reason or "can't be checked",
        }[action.kind]
        if action.kind == Kind.READ:
            return Verdict(Decision.ALLOW)
        reason = f"{shown} {what}"
        if self.mode == "read-only":
            return Verdict(Decision.DENY, f"{reason}, and {self._strict}")
        if self.mode == "auto" and (self.sealed or action.kind in (Kind.WRITE, Kind.EXECUTE)):
            return Verdict(Decision.ALLOW)
        return Verdict(Decision.ASK, reason, reviewable=True)

    def _match(
        self,
        tool: str,
        matches: Callable[[Rule], bool],
        allows: Callable[[Rule], bool] | None = None,
    ) -> tuple[Decision, Rule] | None:
        """The strictest rule that matches, or None. `allows` replaces `matches` for allow
        rules, when they need a closer look."""
        session = {Decision.ALLOW: self.session_rules}
        # While planning, allow rules don't apply: they were written for doing the work.
        decisions: tuple[Decision, ...] = (Decision.DENY, Decision.ASK)
        if not self.planning:
            decisions += (Decision.ALLOW,)
        for decision in decisions:
            test = allows if decision == Decision.ALLOW and allows is not None else matches
            for rule in [*self.policy.rules[decision], *session.get(decision, [])]:
                if rule.covers(tool) and test(rule):
                    return decision, rule
        return None


def _combine(verdicts: Sequence[Verdict]) -> Verdict:
    """One verdict for a call that does several things: the strictest of theirs."""
    if not verdicts:
        return Verdict(Decision.ALLOW)
    worst = strictest(*(v.decision for v in verdicts))
    if worst == Decision.ALLOW:
        return Verdict(Decision.ALLOW)
    chosen = [v for v in verdicts if v.decision == worst]
    reason = "; ".join(dict.fromkeys(v.reason for v in chosen))
    asked = [v for v in verdicts if v.decision == Decision.ASK]
    # "Always" is offered only when its rules would let this whole call run next time.
    rules: tuple[str, ...] = ()
    if all(v.rules for v in asked):
        rules = tuple(dict.fromkeys(r for v in asked for r in v.rules))
    # One part that's the person's to answer makes the whole call theirs.
    return Verdict(worst, reason, rules, reviewable=all(v.reviewable for v in asked))


def _allows(rule: Rule, action: Action) -> bool:
    """Whether an allow rule covers a command. Not by its words alone, so `Bash(cat)` doesn't
    allow `cat > app.py`, nor `bash` fed a here-document. Only a rule for that exact command
    covers one that reaches outside the workspace: `Bash(cat *)` doesn't allow
    `cat < ~/.ssh/id_rsa`. And none covers one whose text doesn't show what it runs or reads,
    such as `cat $(...)` or `... | bash`."""
    if action.opaque:
        return False
    if action.outside and (rule.pattern is None or _has_wildcard(rule.pattern)):
        return False
    # A here-document is part of what runs, so the rule must match the text that shows it.
    texts = {action.display} if action.heredocs else {action.command, action.display}
    return any(rule.matches_command(text) for text in texts)


def _has_wildcard(pattern: str) -> bool:
    unescaped = pattern.replace("[[]", "").replace("[*]", "").replace("[?]", "")
    return any(c in unescaped for c in "*?[")


def _exact_rule(command: str) -> str:
    """A Bash rule for exactly this command, with *, ? and [ escaped so they match themselves."""
    escaped = command.replace("[", "[[]").replace("*", "[*]").replace("?", "[?]")
    return f"Bash({escaped})"


def _brief(command: str, limit: int = 80) -> str:
    """A command's first line, cut short, for a reason the user and the model read."""
    first, newline, _ = command.partition("\n")
    if len(first) > limit or newline:
        return first[:limit].rstrip() + " ..."
    return first


def _matches_path(path: str | None, *, folder: bool = False) -> Callable[[Rule], bool]:
    def matches(rule: Rule) -> bool:
        if rule.pattern is None:
            return True
        if path is None:
            return False
        return rule.may_cover(path, folder=True) if folder else rule.matches_path(path)

    return matches


def denial_message(verdict: Verdict, approval: Approval | None, can_ask: bool) -> str:
    """What the model is told when a call doesn't run, worded so it can choose what to do next."""
    if verdict.decision == Decision.DENY:
        return (
            f"Not run: {verdict.reason}. The user's policy forbids this. Don't try to get the "
            "same effect another way; if the task can't be done without it, say so."
        )
    if not can_ask:
        return (
            f"Not run: {verdict.reason}, which needs the user's approval, and no one is "
            "available to approve it in this run. Find another way that doesn't need it, or "
            "explain what you would have run and why."
        )
    if approval == Approval.NO:
        return (
            f"Not run: the user declined it ({verdict.reason}). Don't retry it; do the task "
            "another way, or ask the user what they'd prefer."
        )
    return f"Not run: {verdict.reason}."
