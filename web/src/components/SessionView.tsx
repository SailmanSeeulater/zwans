"use client";

import { ArrowUp, Check, CornerDownRight, GitFork, ListChecks, Maximize2, MonitorPlay, PanelRightOpen, Paperclip, Redo2, Repeat, RotateCcw, Share2, ShieldAlert, Square, X } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import {
  api,
  download,
  sessionSocket,
  takeFirstPrompt,
  uploadFile,
  type DemoInfo,
  type ForkResult,
  type RedoResult,
  type TrustQuestion,
  type FileChange,
  type Mode,
  type RewindResult,
  type SessionEnvironment,
  type SessionStatus,
  type SessionChanges,
  type UndoableTurns,
} from "@/lib/api";
import {
  attachProblem,
  changesFrom,
  describeUndo,
  kindOf,
  readImage,
  sendsAsImage,
  type Attachment,
  type FileKind,
} from "@/lib/attachments";
import { applyAside, isAsideMessage, newAside, type Aside } from "@/lib/aside";
import { buildCalls } from "@/lib/calls";
import { buildTurns, nextSteps, pendingQuestion, waitingCalls, type RawEvent, type Turn } from "@/lib/events";
import { gotSomewhere, KEEP_GOING } from "@/lib/retry";
import { ACTIVITY, CHANGES, DEFAULT_PANE, readPane, savePane, tabLabel, TERMINAL, withNewPage, type PaneState } from "@/lib/pane";
import { applyOutput, EMPTY_OUTPUT, isOutputMessage, outputEntries, runningCount, type OutputState } from "@/lib/output";
import { fileChanges, latestServer } from "@/lib/preview";
import { handoffPrompt, modelName, stuckReason } from "@/lib/handoff";
import { budgetLevel, COMMANDS, describeAgents, fromFiles, loopState, matching, parseCommand, parseFork, type Parsed } from "@/lib/commands";
import { dollars as money } from "@/lib/format";
import { currentTodos } from "@/lib/todos";
import { sessionChanged } from "@/lib/signals";
import { COMPACTING, livenessOf, phaseOf, tabTitle, turnStartedAt } from "@/lib/working";
import { AskBar, Conversation, type Answer } from "./Conversation";
import { AppSessionContext, type AppSession } from "./AppView";
import { JumpToLatest, typing } from "./Actions";
import { FileChip, MediaSessionContext } from "./Media";
import { ActivityStrip, ContextMeter } from "./Glance";
import { ActivityPanel } from "./ActivityPanel";
import { TerminalPanel, type Typed } from "./TerminalPanel";
import { TypeInTerminal } from "./CommandLine";
import { StudyBar } from "./Study";
import { WorkingLine, ZMark } from "./Working";
import { Inspector, isTab, type InspectorTab } from "./inspector/Inspector";
import { ModelPicker } from "./ModelPicker";
import { Reply } from "./Markdown";
import { TodoList } from "./TodoList";
import { ChangesPanel } from "./ChangesPanel";
import { PlanBar } from "./PlanBar";
import { hasPlan } from "@/lib/planning";
import { FollowBar } from "./FollowBar";
import { GoalBar } from "./GoalBar";
import { describeGoal } from "@/lib/goal";
import { followAfterScroll } from "@/lib/scrolling";
import { SidePane } from "./SidePane";
import { Ticks } from "./Ticks";
import { UnderTheHood } from "./UnderTheHood";
import { TokenMissing, useHasToken } from "./useApi";
import { useMedia } from "./useSidebar";

type Connection = "connecting" | "open" | "closed";

const RECONNECT_MS = 1_000;
const MODES: Record<string, string> = { ask: "Ask before changes", auto: "Auto", "read-only": "Read-only" };
// The composer's toggle, from the strictest: it changes how the next calls are judged.
const MODE_CHOICES: { id: Mode; label: string; about: string }[] = [
  { id: "read-only", label: "Read-only", about: "Read-only: Zwans reads and searches, and changes nothing" },
  { id: "ask", label: "Ask", about: "Ask: Zwans asks before it changes files or runs commands" },
  { id: "auto", label: "Auto", about: "Auto: Zwans edits files without asking; the policy's rules still apply" },
];

export function SessionView() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id") ?? "";
  const tabParam = params.get("tab");
  const tab: InspectorTab | null = isTab(tabParam) ? tabParam : null;
  const hasToken = useHasToken();
  const [events, setEvents] = useState<RawEvent[]>([]);
  const [status, setStatus] = useState<SessionStatus | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");
  const [closedWhy, setClosedWhy] = useState("");
  const [resumable, setResumable] = useState(false); // closed because the server doesn't have it open
  const [resuming, setResuming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [trustAsk, setTrustAsk] = useState<TrustQuestion | null>(null);
  // The latest side question (/btw) and its answer: on this page only, never in the session.
  const [aside, setAside] = useState<Aside | null>(null);
  const [draft, setDraft] = useState("");
  const [demo, setDemo] = useState<DemoInfo | null>(null);
  const [attached, setAttached] = useState<Attachment[]>([]); // files for the next message
  const [dragging, setDragging] = useState(false); // files are being dragged over the conversation
  const [undoable, setUndoable] = useState<UndoableTurns | null>(null);
  const [changes, setChanges] = useState<SessionChanges | null>(null);
  const [undoing, setUndoing] = useState<number | null>(null); // the turn whose undo is being confirmed
  const [undoBusy, setUndoBusy] = useState(false);
  const [generation, setGeneration] = useState(0); // bumped when the session is reopened, to reconnect
  const [animate, setAnimate] = useState(false); // whether new items ease in: not the backlog
  // What commands and background jobs print as they run: streamed apart from the events,
  // never stored, so it's kept here and never reaches the turns.
  const [output, setOutput] = useState<OutputState>(EMPTY_OUTPUT);
  const [jobsAt, setJobsAt] = useState(0); // when the status listing the jobs arrived, in ms
  const [environment, setEnvironment] = useState<{ id: string; found: SessionEnvironment } | null>(null);
  // Keyed by session, as the environment is: this one component shows every session.
  const [environmentProblem, setEnvironmentProblem] = useState<{ id: string; text: string } | null>(null);
  const picker = useRef<HTMLInputElement | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  const pinned = useRef(true); // whether to follow new output to the bottom
  const touchY = useRef<number | null>(null); // where a touch on the conversation began
  const autoResumed = useRef(""); // the session this page has already tried to resume by itself
  const resend = useRef<Record<string, unknown> | null>(null); // a message to send once the session reconnects: a retry
  const lastSent = useRef<Record<string, unknown> | null>(null); // with its attachments, which only this page has
  const composer = useRef<HTMLTextAreaElement | null>(null);
  const [atBottom, setAtBottom] = useState(true);
  const [fresh, setFresh] = useState(false); // something arrived while scrolled up

  const resume = useCallback(async () => {
    setResuming(true);
    try {
      await api<SessionStatus>(`/api/sessions/${encodeURIComponent(id)}/open`, { method: "POST" });
      setNotice(null);
      setConnection("connecting");
      setGeneration((g) => g + 1);
    } catch (error) {
      setNotice(`Couldn't resume it: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setResuming(false);
    }
  }, [id]);

  useEffect(() => {
    if (!id || !hasToken) return;
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ws: WebSocket;
    // Events come a token at a time, far faster than the screen redraws: they're added a
    // frame's worth at once, so the conversation is worked out once a frame, not once each.
    // A hidden tab has no frames, so there a timer does it, for notifications and the title.
    let queued: RawEvent[] = [];
    let cancelFlush: (() => void) | null = null;
    const flush = () => {
      cancelFlush = null;
      const batch = queued;
      queued = [];
      if (batch.length) setEvents((previous) => [...previous, ...batch]);
    };
    const queue = (event: RawEvent) => {
      queued.push(event);
      if (cancelFlush) return;
      if (document.hidden) {
        const timer = setTimeout(flush, 100);
        cancelFlush = () => clearTimeout(timer);
      } else {
        const frame = requestAnimationFrame(flush);
        cancelFlush = () => cancelAnimationFrame(frame);
      }
    };
    const drop = () => {
      cancelFlush?.();
      cancelFlush = null;
      queued = [];
    };
    const connect = () => {
      ws = sessionSocket(id);
      socket.current = ws;
      ws.onopen = () => setConnection("open");
      ws.onmessage = (message) => {
        const data = JSON.parse(String(message.data)) as RawEvent;
        if (data.type === "status") {
          setStatus(data as unknown as SessionStatus);
          setJobsAt(Date.now());
        } else if (isOutputMessage(data)) setOutput((current) => applyOutput(current, data, Date.now()));
        else if (data.type === "backlog") {
          const backlog = (data.events as RawEvent[]) ?? [];
          drop(); // the backlog holds them
          setAnimate(false);
          setEvents(backlog);
          // Once the backlog is on screen, what arrives after it eases in.
          requestAnimationFrame(() => requestAnimationFrame(() => setAnimate(true)));
          // A session started from the home screen arrives with its first task to send.
          const first = backlog.length === 0 ? takeFirstPrompt(id) : null;
          if (first) ws.send(JSON.stringify({ type: "prompt", text: first }));
          else if (resend.current) {
            ws.send(JSON.stringify(resend.current));
            resend.current = null;
          }
        } else if (data.type === "server_error") setNotice(String(data.message));
        else if (data.type === "command_needs_trust") setTrustAsk(data as unknown as TrustQuestion);
        else if (isAsideMessage(data)) setAside((current) => applyAside(current, data));
        else queue(data);
      };
      ws.onclose = (event) => {
        if (stopped) return;
        if (event.code === 4401 || event.code === 4404) {
          setConnection("closed");
          setResumable(event.code === 4404);
          setClosedWhy(
            event.code === 4401
              ? "The server refused this browser's token. Open the link zwans serve printed."
              : "This session isn't open in the server, which happens after the server restarts.",
          );
          // A saved session only needs opening again, so try that once without being asked.
          if (event.code === 4404 && autoResumed.current !== id) {
            autoResumed.current = id;
            void resume();
          }
          return;
        }
        // A laptop's sleep or a network blip. The backlog on reconnecting fills in what was missed.
        setConnection("connecting");
        retry = setTimeout(connect, RECONNECT_MS);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      drop();
      ws.close();
      setOutput(EMPTY_OUTPUT); // the server sends the jobs' output again on connecting
    };
  }, [id, hasToken, generation, resume]);

  useEffect(() => {
    if (!status?.demo || demo) return;
    api<DemoInfo>("/api/demo")
      .then(setDemo)
      .catch(() => undefined);
  }, [status?.demo, demo]);

  const turns = useMemo(() => buildTurns(events), [events]);
  // What an MCP app's view can reach: its server's tools, through the session's policy, and
  // the composer, where what it wants to say waits for the person to send it.
  const live = connection === "open";
  const appSession = useMemo<AppSession | null>(() => {
    if (!live) return null;
    const post = (path: string, body: unknown) =>
      api<unknown>(`/api/sessions/${encodeURIComponent(id)}/apps/${path}`, { method: "POST", body: JSON.stringify(body) });
    return {
      callTool: (server, name, args) => post("call", { server, name, arguments: args }),
      readResource: (server, uri) => post("read", { server, uri }),
      draft: (text) => {
        setDraft(text);
        composer.current?.focus();
      },
    };
  }, [live, id, setDraft]);
  const turnCount = turns.length;
  const custom = fromFiles(status?.commands); // commands from .zwans/commands files
  const planAllowed = Boolean(status && !status.chat && !status.demo);
  const idle = status !== null && !status.running;
  // The first letter of a message has a local model load and read the prompt, so its reply
  // starts sooner. The server ignores it for other models.
  const writing = draft !== "";
  useEffect(() => {
    if (writing && live && idle) socket.current?.send(JSON.stringify({ type: "typing" }));
  }, [writing, live, idle]);

  // What can be undone changes as turns finish, so ask again whenever the session settles.
  useEffect(() => {
    if (!id || !hasToken || !idle) return;
    let current = true;
    api<UndoableTurns>(`/api/sessions/${encodeURIComponent(id)}/turns`)
      .then((found) => current && setUndoable(found))
      .catch(() => current && setUndoable(null));
    return () => {
      current = false;
    };
  }, [id, hasToken, idle, turnCount, generation]);
  const hood = useMemo(() => buildCalls(events), [events]);

  const [pane, setPane] = useState<PaneState>(DEFAULT_PANE);
  useEffect(() => {
    // localStorage only exists in the browser.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPane(readPane());
  }, []);
  const changePane = useCallback((next: PaneState) => {
    setPane(next);
    savePane(next);
  }, []);
  // In a narrow window there's no room beside the conversation, so the pane lies over it,
  // closed until it's asked for; whether it's open in a wide window is remembered apart.
  const narrow = useMedia("(max-width: 1100px)");
  const [peeking, setPeeking] = useState(false);
  const paneOpen = narrow ? peeking : pane.open;
  const updatePane = useCallback(
    (next: PaneState) => {
      if (narrow) setPeeking(next.open);
      changePane(narrow ? { ...next, open: pane.open } : next);
    },
    [narrow, changePane, pane.open],
  );
  // A command someone asked to have at their terminal's prompt: its tab opens, and it goes
  // there once the shell is up (TerminalPanel.tsx).
  const [shelved, setShelved] = useState<string | null>(null); // a finished study put away
  const [typed, setTyped] = useState<(Typed & { id: string }) | null>(null); // for that session only
  const typeInTerminal = useCallback(
    (command: string) => {
      updatePane({ ...pane, open: true, active: TERMINAL });
      setTyped({ id, command, from: document.activeElement, done: () => setTyped(null) });
    },
    [id, pane, updatePane],
  );
  // What the session has changed: asked for whenever it settles, and as tool calls finish
  // while the Changes tab is showing, so the list grows as the files do.
  const finished = useMemo(() => events.filter((e) => e.type === "tool_result").length, [events]);
  const watchingChanges = paneOpen && pane.active === CHANGES;
  const changesFor = idle || watchingChanges ? finished : -1;
  useEffect(() => {
    if (!id || !hasToken || changesFor < 0) return;
    let current = true;
    const ask = setTimeout(() => {
      api<SessionChanges>(`/api/sessions/${encodeURIComponent(id)}/changes`)
        .then((found) => current && setChanges(found))
        .catch(() => undefined);
    }, idle ? 0 : 400);
    return () => {
      current = false;
      clearTimeout(ask);
    };
  }, [id, hasToken, idle, changesFor, turnCount, generation]);
  // The Activity tab: where the session runs, asked for when the tab shows and again after
  // each turn, since a turn can start an MCP server or load a tool; and what's running.
  const [signedIn, setSignedIn] = useState(0);
  const showingActivity = paneOpen && pane.active === ACTIVITY;
  const turnsEnded = useMemo(() => events.filter((e) => e.type === "turn_ended").length, [events]);
  useEffect(() => {
    if (!id || !hasToken || !live || !showingActivity) return;
    let current = true;
    api<SessionEnvironment>(`/api/sessions/${encodeURIComponent(id)}/environment`)
      .then((found) => {
        if (!current) return;
        setEnvironment({ id, found });
        setEnvironmentProblem(null);
      })
      .catch((error: unknown) => {
        if (current) setEnvironmentProblem({ id, text: `Couldn't find out: ${error instanceof Error ? error.message : String(error)}` });
      });
    return () => {
      current = false;
    };
  }, [id, hasToken, live, showingActivity, turnsEnded, generation, signedIn]);
  // Signing in to an MCP server: the page opens in a new tab, and this ends when that does.
  // The tab opens at once, empty, since a browser blocks one that opens after a wait. The
  // desktop app hands addresses to the browser instead, whenever they come.
  const signIn = useCallback(
    async (server: string) => {
      const base = `/api/sessions/${encodeURIComponent(id)}/mcp/login`;
      const body = JSON.stringify({ server });
      const desktop = Boolean(window.zwansDesktop);
      const tab = desktop ? null : window.open("", "_blank");
      let away = false;
      try {
        const { url } = await api<{ url: string | null }>(base, { method: "POST", body });
        if (url === null) tab?.close();
        else {
          if (tab) {
            tab.opener = null;
            tab.location.href = url;
          } else if (desktop) window.open(url, "_blank", "noopener,noreferrer");
          else throw new Error("Your browser blocked the sign-in page. Allow pop-ups here and try again.");
          away = true;
          await api(`${base}/done`, { method: "POST", body });
        }
        setSignedIn((count) => count + 1);
      } catch (error) {
        if (!away) tab?.close();
        throw error;
      }
    },
    [id],
  );
  const entries = useMemo(() => outputEntries(output, status?.jobs, turns, jobsAt), [output, status?.jobs, turns, jobsAt]);
  // A shell beside the conversation, for a session with a folder, when the server allows it.
  const terminalAllowed = Boolean(status?.terminal && !status.demo && !status.chat);

  // While the pane's edge is dragged, a conversation that was following new output keeps
  // its last line in view as its text rewraps.
  // A reply types out a little each frame (useSmoothText), between events: while following,
  // the view keeps up with the content as it grows, not only when an event arrives.
  const followGrowth = useCallback((column: HTMLDivElement | null) => {
    if (!column || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      const box = scroller.current;
      if (box && pinned.current) box.scrollTop = box.scrollHeight;
    });
    observer.observe(column);
    return () => observer.disconnect();
  }, []);
  const followWhileResizing = useCallback(() => {
    const box = scroller.current;
    if (box && pinned.current) box.scrollTop = box.scrollHeight;
  }, []);
  // The server says which questions it is still waiting on; a call it has dropped isn't one.
  const waiting = waitingCalls(turns, status?.waiting_for);
  // The model's own question, which the composer answers while it's waiting.
  const asked = connection === "open" && (!status || status.waiting_for.includes("question"));
  const question = asked ? pendingQuestion(turns) : null;
  const steps = useMemo(() => nextSteps(events), [events]);
  const todos = currentTodos(turns);
  const liveness = livenessOf(status);

  useEffect(() => {
    const title = status?.title || (status?.chat ? "New chat" : status ? "New session" : "");
    document.title = tabTitle(title, liveness, status?.waiting_for.length ?? 0);
    return () => {
      document.title = "Zwans";
    };
  }, [status, liveness]);

  // The sidebar shows this session working, waiting or idle: tell it at once, not at its
  // next refresh, so a stopped turn doesn't still read "waiting for you" for seconds.
  const seenLiveness = useRef<string | null>(null);
  useEffect(() => {
    if (!status) return;
    if (seenLiveness.current !== null && seenLiveness.current !== liveness) sessionChanged();
    seenLiveness.current = liveness;
  }, [status, liveness]);

  useLayoutEffect(() => {
    const box = scroller.current;
    if (box && pinned.current) box.scrollTop = box.scrollHeight;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- marks what arrived out of view
    else if (events.length) setFresh(true);
  }, [events.length, waiting.length, tab]);

  // The person scrolled up themselves: stop following, even if they're still close to the end.
  const unpin = useCallback(() => {
    pinned.current = false;
    setAtBottom(false);
  }, []);

  const jumpToLatest = useCallback(() => {
    const box = scroller.current;
    if (!box) return;
    pinned.current = true;
    setFresh(false);
    box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
  }, []);

  const send = useCallback((message: Record<string, unknown>) => {
    socket.current?.send(JSON.stringify(message));
  }, []);
  // Stopping a job doesn't start a turn: Zwans hears of it with the next message.
  const stopJob = useCallback((job: string) => send({ type: "job_stop", job }), [send]);

  const answer = useCallback(
    (callId: string, value: Answer) => send({ type: "approve", call_id: callId, answer: value }),
    [send],
  );

  const dismissAside = useCallback(() => {
    setAside((current) => {
      if (current && !current.done) send({ type: "aside_stop", id: current.id }); // save the rest
      return null;
    });
  }, [send]);

  const runCommand = (command: Parsed) => {
    if (command.name === "unknown") {
      const names = [...COMMANDS, ...custom].map((c) => `/${c.name}`);
      const broken = status?.command_problems?.find((p) => p.startsWith(`${command.typed.slice(1)}.md`));
      setNotice(broken ?? `There's no ${command.typed}. The commands are ${names.join(", ")}.`);
      return;
    }
    setNotice(null);
    if (command.name === "btw") {
      if (!command.argument) {
        setNotice("Say what to ask: /btw why did you pick that file?");
        return;
      }
      if (status?.demo) {
        setNotice("The demo replays a recorded session, so it can't answer a question.");
        return;
      }
      if (aside && !aside.done) send({ type: "aside_stop", id: aside.id }); // this one replaces it
      const asked = newAside(command.argument);
      setAside(asked);
      send({ type: "aside", id: asked.id, text: asked.question });
    } else if (command.name === "custom") {
      pinned.current = true;
      send({ type: "command", name: command.command, argument: command.argument });
    } else if (command.name === "plan") {
      if (!planAllowed) {
        setNotice("Plan mode needs a project: a chat or the demo can't change files anyway.");
        return;
      }
      const off = command.argument.toLowerCase() === "off";
      if (command.argument) pinned.current = true;
      send(off ? { type: "plan", on: false } : { type: "plan", on: true, task: command.argument });
    } else if (command.name === "agent") {
      const name = command.argument;
      if (!name) {
        setNotice(describeAgents(status?.agents ?? [], status?.agent));
        return;
      }
      send({ type: "agent", name: name.toLowerCase() === "off" ? null : name });
    } else if (command.name === "go") {
      if (!status?.planning) {
        setNotice("There's no plan to carry out: /plan <task> asks for one first.");
        return;
      }
      pinned.current = true;
      send({ type: "go" });
    } else if (command.name === "loop") {
      if (!command.argument) {
        setNotice("Say what to check: /loop until pytest -q, or /loop 8 until \"npm test\" fix the dates.");
        return;
      }
      pinned.current = true;
      send({ type: "loop", argument: command.argument });
    } else if (command.name === "goal") {
      if (!command.argument) {
        setNotice(describeGoal(status?.goal));
        return;
      }
      pinned.current = true;
      send({ type: "goal", argument: command.argument });
    } else if (command.name === "study") {
      if (!command.argument) {
        setNotice("Say what to learn: /study how CRDTs merge text");
        return;
      }
      pinned.current = true;
      setShelved(null);
      send({ type: "study", argument: command.argument });
    } else if (command.name === "compact") {
      pinned.current = true;
      send({ type: "compact" });
    } else if (command.name === "undo") {
      const last = undoable?.turns[0]?.turn;
      if (status?.running || last === undefined) {
        setNotice(status?.running ? "Stop the turn before undoing." : (undoable?.problem ?? "Nothing to undo yet."));
        return;
      }
      setUndoing(last);
    } else if (command.name === "redo") {
      void redo();
    } else if (command.name === "fork") {
      const asked = parseFork(command.argument);
      if (!asked) {
        setNotice("/fork takes a turn's number, and --keep-files to leave the files as they are.");
        return;
      }
      void fork(asked.turn, asked.files);
    } else if (!command.argument) {
      const cap = status?.budget;
      const spent = status?.dollars ?? 0;
      setNotice(
        cap == null
          ? `No budget: ${money(spent)} spent so far. /budget 2 sets one.`
          : `${money(spent)} of ${money(cap)} spent. /budget off clears it.`,
      );
      return;
    } else {
      send({ type: "budget", dollars: command.argument });
    }
    setDraft("");
  };

  const prompt = (text: string) => {
    if (!text.trim() && attached.length === 0) return;
    if (attached.some((a) => a.busy)) {
      setNotice("Wait a moment: the files are still uploading.");
      return;
    }
    const command = attached.length === 0 ? parseCommand(text, custom) : null;
    if (command) {
      runCommand(command);
      return;
    }
    setNotice(null);
    pinned.current = true;
    const message: Record<string, unknown> = { type: "prompt", text: text.trim() };
    const images = attached.flatMap((a) => (a.image ? [{ name: a.name, data: a.image.data }] : []));
    const files = attached.flatMap((a) => (a.upload ? [a.upload.path] : []));
    if (images.length) message.images = images;
    if (files.length) message.files = files;
    lastSent.current = message;
    send(message);
    setDraft("");
    setAttached([]);
  };

  const answerQuestion = (text: string) => {
    if (!text.trim()) return;
    pinned.current = true;
    send({ type: "answer", text: text.trim() });
    setDraft("");
  };

  // Any file: an image goes with the message as itself, anything else is uploaded to the
  // workspace now, and the server says how it will reach the model (lib/attachments.ts).
  const attach = async (files: Iterable<File>) => {
    const list = [...attached]; // what's attached so far, for the limits
    for (const file of files) {
      const problem = attachProblem(file, list);
      if (problem) {
        setNotice(problem);
        continue;
      }
      const key = `${Date.now()}-${Math.random()}`;
      const name = file.name || "pasted file";
      if (sendsAsImage(file)) {
        try {
          const entry: Attachment = { key, name, kind: "image", size: file.size, image: await readImage(file) };
          list.push(entry);
          setAttached((previous) => [...previous, entry]);
        } catch (error) {
          setNotice(error instanceof Error ? error.message : String(error));
        }
        continue;
      }
      const entry: Attachment = { key, name, kind: kindOf(file), size: file.size, busy: true };
      list.push(entry);
      setAttached((previous) => [...previous, entry]);
      uploadFile(id, file)
        .then((up) => {
          const done = { name: up.name, kind: up.kind as FileKind, upload: { path: up.path, how: up.how }, busy: false };
          setAttached((previous) => previous.map((a) => (a.key === key ? { ...a, ...done } : a)));
        })
        .catch((error: unknown) => {
          setNotice(`Couldn't attach ${name}: ${error instanceof Error ? error.message : String(error)}`);
          setAttached((previous) => previous.filter((a) => a.key !== key));
        });
    }
  };

  /** The message that sends a turn's prompt again, or null when its attachments are gone. */
  const messageOf = (turn: Turn): Record<string, unknown> | null => {
    if (lastSent.current?.text === turn.prompt.trim()) return lastSent.current;
    return turn.images + (turn.files?.length ?? 0) > 0 ? null : { type: "prompt", text: turn.prompt };
  };

  const afterError = (turn: Turn, how: "again" | "on") => {
    if (how === "on") {
      setNotice(null);
      pinned.current = true;
      send({ type: "prompt", text: KEEP_GOING });
      return;
    }
    // What the turn did is undone first, where it can be. One the model never answered left
    // nothing: the server has dropped its prompt already.
    if (gotSomewhere(turn) && undoable && !undoable.problem) {
      void undo(turn.number, true);
      return;
    }
    const message = messageOf(turn);
    if (message) {
      setNotice(null);
      pinned.current = true;
      send(message);
    } else {
      setDraft(turn.prompt);
      setNotice("Its attachments weren't kept: attach them again to resend it.");
    }
  };

  const undo = async (turn: number, again = false) => {
    setUndoBusy(true);
    try {
      const result = await api<RewindResult>(`/api/sessions/${encodeURIComponent(id)}/rewind`, {
        method: "POST",
        body: JSON.stringify({ turn }),
      });
      setUndoing(null);
      setStatus(result.status);
      setEvents([]);
      setUndoable(null);
      const undone = turns.find((t) => t.number === turn);
      const hadImages = (undone?.images ?? 0) + (undone?.files?.length ?? 0);
      const message = again && undone ? messageOf(undone) : null;
      if (message) {
        resend.current = message; // sent as soon as the session is back
        pinned.current = true;
        setNotice(null);
      } else {
        setDraft(result.draft);
        const reattach = hadImages ? " Its attachments weren't kept: attach them again to resend it." : "";
        setNotice(`Went back to before turn ${turn}. ${describeUndo(result.undone)}${reattach}`);
      }
      setGeneration((g) => g + 1);
    } catch (error) {
      setNotice(`Couldn't undo: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setUndoBusy(false);
    }
  };

  const [forking, setForking] = useState(false);
  const fork = async (turn: number | null, files = true) => {
    setForking(true);
    try {
      const result = await api<ForkResult>(`/api/sessions/${encodeURIComponent(id)}/fork`, {
        method: "POST",
        body: JSON.stringify({ turn, files }),
      });
      setNotice(null);
      router.push(`/session/?id=${encodeURIComponent(result.status.id)}`);
    } catch (error) {
      setNotice(`Couldn't fork it: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setForking(false);
    }
  };

  const [redoing, setRedoing] = useState(false);
  const redo = async () => {
    setRedoing(true);
    try {
      const result = await api<RedoResult>(`/api/sessions/${encodeURIComponent(id)}/redo`, { method: "POST" });
      setStatus(result.status);
      setEvents([]);
      setUndoable(null);
      setDraft("");
      const files = result.redone.length
        ? `Brought back ${result.redone.map((f) => f.path).slice(0, 4).join(", ")}${result.redone.length > 4 ? ` and ${result.redone.length - 4} more` : ""}.`
        : "No files changed.";
      setNotice(`Redid turn ${result.turn}. ${files}`);
      setGeneration((g) => g + 1);
    } catch (error) {
      setNotice(`Couldn't redo: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setRedoing(false);
    }
  };

  const openTab = useCallback(
    (next: InspectorTab | null) => {
      const base = `/session/?id=${encodeURIComponent(id)}`;
      router.replace(next ? `${base}&tab=${next}` : base, { scroll: false });
    },
    [id, router],
  );
  const closeInspector = useCallback(() => openTab(null), [openTab]);
  const [sharing, setSharing] = useState(false);
  const [shared, setShared] = useState(false);
  const shareReplay = async () => {
    setSharing(true);
    try {
      const name = await download(`/api/sessions/${encodeURIComponent(id)}/replay`, `zwans-replay-${id}.html`);
      setNotice(`Saved ${name}: it plays this session back in any browser, so you can send it to anyone. Keys and tokens are masked.`);
      setShared(true);
      setTimeout(() => setShared(false), 2_400);
    } catch (error) {
      setNotice(`Couldn't make the replay: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setSharing(false);
    }
  };
  const loop = useMemo(() => loopState(events), [events]);
  const planning = Boolean(status?.planning);
  const planned = hasPlan(events, planning);
  const menu = matching(draft, custom);

  // Local first: when a turn on a model on this machine gets stuck, offer to hand the task
  // to the stronger model the config names. Nothing is sent until the person says so.
  const lastTurn = turns.at(-1);
  const stuck = status?.local && status.handoff_model && !status.running ? stuckReason(lastTurn) : null;
  const [handoffDismissed, setHandoffDismissed] = useState<number | null>(null);
  const [handingOff, setHandingOff] = useState(false);
  const offerHandoff = stuck !== null && connection === "open" && handoffDismissed !== lastTurn?.number;
  const handOff = async () => {
    if (!status?.handoff_model || !stuck) return;
    const from = modelName(status.model);
    setHandingOff(true);
    try {
      const next = await api<SessionStatus>(`/api/sessions/${encodeURIComponent(id)}/model`, {
        method: "POST",
        body: JSON.stringify({ name: status.handoff_model }),
      });
      setStatus(next);
      setNotice(null);
      pinned.current = true;
      send({ type: "prompt", text: handoffPrompt(from, stuck) });
    } catch (error) {
      setNotice(`Couldn't hand off: ${error instanceof Error ? error.message : String(error)}`);
    } finally {
      setHandingOff(false);
    }
  };

  // Live preview: a dev server the session's commands started is offered beside the
  // conversation, once, and pages set to live reload when files change.
  const server = useMemo(() => latestServer(turns), [turns]);
  const changedFiles = useMemo(() => fileChanges(turns), [turns]);
  const [dismissed, setDismissed] = useState<string | null>(null);
  const serverOpen = server !== null && pane.pages.some((p) => p.url === server);
  const offerServer = server !== null && !serverOpen && dismissed !== server;
  const previewServer = () => {
    if (!server) return;
    updatePane(withNewPage(pane, `p${Date.now().toString(36)}`, server, true));
  };

  // Esc stops a turn, / goes to the message box, J to the latest message, and the
  // platform's modifier with \\ shows or hides the side pane.
  const runningNow = status?.running ?? false;
  const hasAside = aside !== null;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      // Keys typed in the terminal are the shell's: Esc there belongs to vim, say.
      if ((event.target as HTMLElement | null)?.closest?.(".term-screen")) return;
      if (event.key === "Escape" && narrow && peeking) {
        setPeeking(false);
        return;
      }
      // A side answer is put away before Esc reaches the turn: the nearest thing shuts first.
      if (event.key === "Escape" && hasAside && (!typing(event) || event.target === composer.current)) {
        dismissAside();
        return;
      }
      if (event.key === "Escape" && runningNow && (!typing(event) || event.target === composer.current)) {
        send({ type: "interrupt" });
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key === "\\") {
        event.preventDefault();
        updatePane({ ...pane, open: !paneOpen });
        return;
      }
      if (typing(event) || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "/") {
        event.preventDefault();
        composer.current?.focus();
      } else if (event.key === "j") {
        jumpToLatest();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [runningNow, hasAside, dismissAside, send, pane, paneOpen, narrow, peeking, updatePane, jumpToLatest]);

  if (hasToken === false) {
    return (
      <main className="page">
        <TokenMissing />
      </main>
    );
  }

  if (tab) {
    return (
      <Inspector
        tab={tab}
        onTab={openTab}
        onClose={closeInspector}
        sessionId={id}
        status={status}
        events={events}
        data={hood}
      />
    );
  }

  const running = status?.running ?? false;
  const nextDemoPrompt = demo && !running ? demo.prompts[turns.filter((t) => t.prompt).length] : undefined;
  const warnings = (status?.warnings ?? []).filter((w) => !(status?.demo && w === demo?.note));

  const hasPane = Boolean(status) || connection !== "closed";

  return (
    <TypeInTerminal.Provider value={terminalAllowed && live ? typeInTerminal : null}>
    <div className="session" style={{ "--pane-width": `${pane.width}px` } as CSSProperties}>
      <div
        className="session-main"
        data-dragging={dragging || undefined}
        onDragOver={(e) => {
          if (connection !== "open" || !e.dataTransfer.types.includes("Files")) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "copy";
          if (!dragging) setDragging(true);
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={(e) => {
          setDragging(false);
          if (connection !== "open" || !e.dataTransfer.files.length) return;
          e.preventDefault();
          void attach(Array.from(e.dataTransfer.files));
        }}
      >
        <header className="session-head glass">
          <h1 title={status?.title || undefined}>
            {status?.title || (connection === "closed" ? "Session" : status?.chat ? "New chat" : "New session")}
          </h1>
          {status && (
            <>
              {status.chat ? (
                <span className="pill pill-quiet" title="No project folder, and no file or command tools">
                  Chat
                </span>
              ) : (
                <>
                  <span className="pill pill-quiet mono head-folder" title={status.workspace}>
                    {status.workspace.split("/").filter(Boolean).at(-1)}
                  </span>
                  {planning ? (
                    <span className="pill" title={`Plan mode: nothing changes until you approve. Then ${MODES[status.mode] ?? status.mode} again.`}>
                      Plan
                    </span>
                  ) : (
                    <span className="pill pill-quiet head-mode">{MODES[status.mode] ?? status.mode}</span>
                  )}
                  {status.agent && (
                    <span className="pill mono" title="The agent type this session works as. /agent off goes back.">
                      {status.agent}
                    </span>
                  )}
                </>
              )}
              {!status.demo && (
                <ModelPicker
                  model={status.model}
                  disabled={running || connection !== "open"}
                  onChoose={async (name) => {
                    const next = await api<SessionStatus>(`/api/sessions/${encodeURIComponent(id)}/model`, {
                      method: "POST",
                      body: JSON.stringify({ name }),
                    });
                    setStatus(next);
                    setNotice(`Switched to ${next.model}. The next message goes to it.`);
                  }}
                  onError={setNotice}
                />
              )}
              {status.demo && <span className="pill">Demo</span>}
            </>
          )}
          <span style={{ flex: 1 }} />
          {status && status.budget != null && (
            <span
              className="budget-pill"
              data-level={budgetLevel(status.dollars, status.budget)}
              title={`Budget: ${money(status.dollars)} of ${money(status.budget)} spent. /budget changes it.`}
            >
              <span className="budget-bar" aria-hidden="true">
                <span style={{ width: `${Math.min(100, (status.dollars / (status.budget || 1)) * 100)}%` }} />
              </span>
              {money(status.dollars)} / {money(status.budget)}
            </span>
          )}
          {status && status.context_tokens > 0 && (
            <ContextMeter
              tokens={status.context_tokens}
              compactAt={status.compact_at ?? 200_000}
              onOpen={() => openTab("context")}
            />
          )}
          <button
            className="button button-quiet icon-button share-button"
            onClick={() => void shareReplay()}
            disabled={turnCount === 0 || sharing}
            title="Share a replay: save this session as one HTML file that plays it back, to send to anyone"
            aria-label={shared ? "Replay saved" : "Share a replay"}
            data-saved={shared || undefined}
            style={shared ? { color: "var(--ok)" } : undefined}
          >
            {shared ? <Check size={14} aria-hidden="true" /> : <Share2 size={14} aria-hidden="true" />}
          </button>
          <button
            className="button button-quiet icon-button head-fork"
            onClick={() => void fork(null)}
            disabled={turnCount === 0 || forking || running || connection !== "open" || Boolean(status?.demo)}
            title="Fork: a new session with this conversation so far. A turn's own fork button starts from that turn."
            aria-label="Fork this session"
          >
            <GitFork size={14} aria-hidden="true" />
          </button>
          <button className="button button-quiet" onClick={() => openTab("context")} title="Open the inspector" aria-label="Inspect">
            <Maximize2 size={14} aria-hidden="true" />
            <span className="head-label">Inspect</span>
          </button>
          {hasPane && !paneOpen && (
            <button
              className="button button-quiet icon-button pane-show"
              onClick={() => updatePane({ ...pane, open: true })}
              aria-label="Show the side pane"
              title="Show the side pane"
            >
              <PanelRightOpen size={14} aria-hidden="true" />
            </button>
          )}
        </header>

        <div className="session-body">
        <ActivityStrip turns={turns} />
        <div
          className="session-scroll"
          ref={scroller}
          onScroll={(e) => {
            const box = e.currentTarget;
            pinned.current = followAfterScroll(pinned.current, box.scrollHeight - box.scrollTop - box.clientHeight);
            if (pinned.current !== atBottom) setAtBottom(pinned.current);
            if (pinned.current && fresh) setFresh(false);
          }}
          onWheel={(e) => {
            if (e.deltaY < 0) unpin();
          }}
          onTouchStart={(e) => {
            touchY.current = e.touches[0]?.clientY ?? null;
          }}
          onTouchMove={(e) => {
            const y = e.touches[0]?.clientY;
            if (touchY.current != null && y != null && y > touchY.current + 4) unpin(); // dragging down scrolls up
          }}
          onKeyDown={(e) => {
            if (["ArrowUp", "PageUp", "Home"].includes(e.key)) unpin();
          }}
          onPointerDown={(e) => {
            // A press on the scrollbar, which sits past the content box.
            const box = e.currentTarget;
            if (e.nativeEvent.offsetX > box.clientWidth) unpin();
          }}
        >
          <div className="session-column" ref={followGrowth}>
            {status?.demo && demo && (
              <div className="callout">
                <div className="callout-title">Demo</div>
                {demo.note}
              </div>
            )}
            {warnings.map((warning) => (
              <div key={warning} className="notice notice-warn">
                {warning}
              </div>
            ))}
            {(turns.length > 0 || connection !== "closed") && (
              <AppSessionContext.Provider value={appSession}>
              <MediaSessionContext.Provider value={id || null}>
              <Conversation
                turns={turns}
                onAnswer={connection === "open" ? answer : undefined}
                undoable={running ? undefined : new Set(undoable?.turns.map((t) => t.turn) ?? [])}
                onUndo={connection === "open" ? setUndoing : undefined}
                streaming={running && !turns.at(-1)?.stop}
                animate={animate}
                onRetry={connection === "open" && !running ? (turn) => void undo(turn, true) : undefined}
                onAfterError={connection === "open" && !running && !status?.demo && !undoBusy ? afterError : undefined}
                onFork={connection === "open" && !running && !status?.demo && !forking ? (turn) => void fork(turn) : undefined}
              />
              </MediaSessionContext.Provider>
              </AppSessionContext.Provider>
            )}
            {offerHandoff && status?.handoff_model && (
              <div className="handoff" role="group" aria-label="Hand off">
                <ZMark size={16} mood="still" />
                <div className="handoff-text">
                  <strong>{modelName(status.model)} seems stuck.</strong> It {stuck}. Hand the task to{" "}
                  {modelName(status.handoff_model)}? It picks up with the whole conversation so far, and its calls
                  cost money.
                </div>
                <div className="handoff-actions">
                  <button className="button button-primary button-small" onClick={() => void handOff()} disabled={handingOff}>
                    {handingOff ? "Handing off…" : `Hand off to ${modelName(status.handoff_model).replace(/^Claude /, "")}`}
                  </button>
                  <button className="button button-quiet button-small" onClick={() => setHandoffDismissed(lastTurn?.number ?? 0)}>
                    Keep going here
                  </button>
                </div>
              </div>
            )}
            {running && waiting.length === 0 && !question && (
              <WorkingLine
                phase={status?.compacting ? COMPACTING : phaseOf(turns)}
                startedAt={turnStartedAt(events)}
                outputTokens={status?.compacting ? 0 : (turns.at(-1)?.outputTokens ?? 0)}
              />
            )}
          </div>
        </div>
        <JumpToLatest shown={!atBottom} fresh={fresh} onJump={jumpToLatest} />
        </div>

        {connection === "closed" && (
          <div className="composer glass">
            <div className="notice notice-bad">{closedWhy}</div>
            {notice && <div className="notice notice-warn">{notice}</div>}
            {resumable && (
              <div className="row">
                <button className="button button-primary" onClick={() => void resume()} disabled={resuming}>
                  {resuming ? "Resuming…" : "Try again"}
                </button>
                <Link className="button" href="/">
                  New session
                </Link>
              </div>
            )}
          </div>
        )}
        <div className="composer glass" style={connection === "closed" ? { display: "none" } : undefined}>
          {aside && (
            <section className="aside" aria-label="Side answer" aria-live="polite" aria-busy={!aside.done}>
              <header className="aside-head">
                <span className="aside-tag mono">/btw</span>
                <span className="aside-question">{aside.question}</span>
                <button
                  className="button button-quiet icon-button aside-close"
                  onClick={dismissAside}
                  aria-label="Put the side answer away"
                  title="Put away (Esc)"
                >
                  <X size={14} aria-hidden="true" />
                </button>
              </header>
              <div className="aside-body">
                {aside.answer ? (
                  <Reply text={aside.answer} streaming={!aside.done} />
                ) : (
                  !aside.error && <p className="aside-wait muted">Answering…</p>
                )}
                {aside.error && <p className="aside-error">{aside.error}</p>}
              </div>
              <footer className="aside-foot muted small">Not added to the conversation.</footer>
            </section>
          )}
          {notice && <div className="notice notice-warn">{notice}</div>}
          {offerServer && server && (
            <div className="server-found" role="status">
              <span className="server-found-dot" aria-hidden="true" />
              <span className="server-found-text">
                A dev server is up at <span className="mono">{tabLabel(server)}</span>
              </span>
              <button className="button button-primary button-small" onClick={previewServer}>
                <MonitorPlay size={13} aria-hidden="true" />
                Preview
              </button>
              <button
                className="button button-quiet icon-button"
                onClick={() => setDismissed(server)}
                aria-label="Not now"
                title="Not now"
              >
                <X size={13} aria-hidden="true" />
              </button>
            </div>
          )}
          {planning && (
            <PlanBar
              running={running}
              planned={planned}
              ready={connection === "open"}
              onGo={() => {
                pinned.current = true;
                send({ type: "go" });
              }}
              onLeave={() => send({ type: "plan", on: false })}
            />
          )}
          {status?.goal && (
            <GoalBar
              goal={status.goal}
              running={running}
              ready={connection === "open"}
              onPause={() => send({ type: "goal", argument: "pause" })}
              onResume={() => {
                pinned.current = true;
                send({ type: "goal", argument: "resume" });
              }}
              onClear={() => send({ type: "goal", argument: "clear" })}
            />
          )}
          {status?.study && status.study.status !== "dropped" && shelved !== status.study.topic && (
            <StudyBar
              study={status.study}
              ready={connection === "open"}
              onKeep={() => send({ type: "study_keep" })}
              onDismiss={() => setShelved(status.study?.topic ?? null)}
            />
          )}
          {status?.follow && (
            <FollowBar follow={status.follow} ready={connection === "open"} onStop={() => send({ type: "follow_stop" })} />
          )}
          {(status?.background?.length ?? 0) > 0 && (
            <div className="loop-chip" role="status">
              <ZMark size={13} mood="run" />
              <span>
                {status?.background?.join(", ")} working in the background: {status?.background?.length === 1 ? "its report goes" : "their reports go"} to
                Zwans with your next message
              </span>
            </div>
          )}
          {!running && status?.redo && connection === "open" && undoing === null && (
            <div className="server-found" role="status">
              <Redo2 size={14} aria-hidden="true" />
              <span className="server-found-text">
                Turn {status.redo.turn} was undone{status.redo.prompt ? `: ${status.redo.prompt.split("\n")[0]}` : ""}
              </span>
              <button className="button button-small" onClick={() => void redo()} disabled={redoing}>
                {redoing ? "Redoing…" : "Redo"}
              </button>
            </div>
          )}
          {running && loop?.active && (
            <div className="loop-chip" role="status">
              <ZMark size={13} mood="run" />
              <span>
                Looping until <span className="mono">{loop.check}</span>
              </span>
              <span className="loop-chip-count">
                {loop.fresh ? "fresh round" : "turn"} {Math.min(loop.round + 1, loop.rounds)} of {loop.rounds}
              </span>
            </div>
          )}
          {trustAsk && (
            <div className="trust-ask" role="alertdialog" aria-label="Trust this command?">
              <ShieldAlert size={16} aria-hidden="true" />
              <div className="trust-ask-text">
                <strong>/{trustAsk.name} runs a command from this project</strong>
                <span className="muted small">
                  <span className="mono">{trustAsk.path}</span> came with the folder and runs{" "}
                  {trustAsk.runs ? <Ticks text={trustAsk.runs} /> : <><code>{trustAsk.check}</code> after each turn</>}. Trust
                  it as it is now? A change to the file asks again.
                </span>
              </div>
              <button className="button button-quiet" onClick={() => setTrustAsk(null)}>
                Cancel
              </button>
              <button
                className="button button-primary"
                onClick={() => {
                  pinned.current = true;
                  send({ type: "command", name: trustAsk.name, argument: trustAsk.argument, trust: true });
                  setTrustAsk(null);
                  setDraft("");
                }}
              >
                Trust and run
              </button>
            </div>
          )}
          {menu.length > 0 && (
            <ul className="slash-menu" role="listbox" aria-label="Commands">
              {menu.map((command) => (
                <li key={command.name}>
                  <button
                    role="option"
                    aria-selected={false}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => {
                      setDraft(`/${command.name} `);
                      composer.current?.focus();
                    }}
                  >
                    <span className="mono slash-name">/{command.name}</span>
                    <span className="mono muted small">{command.args}</span>
                    <span className="slash-about">
                      {command.about}
                      {command.runs && <span className="muted"> · runs {command.runs}</span>}
                    </span>
                    {command.scope && (
                      <span className="slash-scope" title={command.check ? `Loops until ${command.check} passes` : undefined}>
                        {command.check ? <Repeat size={11} aria-hidden="true" /> : null}
                        {command.scope === "project" ? "project" : "yours"}
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {running && (status?.queued?.length ?? 0) > 0 && (
            <ul className="queued" aria-label="Sent, waiting for Zwans's next step">
              {status?.queued?.map((text, i) => (
                <li key={i} className="queued-item">
                  <span className="queued-dot" aria-hidden="true" />
                  <span className="queued-text">{text}</span>
                  <span className="muted small">at the next step</span>
                </li>
              ))}
            </ul>
          )}
          {undoing !== null && !running && (
            <UndoConfirm
              turn={undoing}
              files={changesFrom(undoable?.turns ?? [], undoing)}
              busy={undoBusy}
              onUndo={() => void undo(undoing)}
              onCancel={() => setUndoing(null)}
            />
          )}
          {/* The plan stays in view while it's being worked through, but gives way to a
              question, so the buttons to answer it always fit. */}
          {running && waiting.length === 0 && !question && todos && todos.length > 0 && (
            <TodoList todos={todos} />
          )}
          {connection === "open" &&
            waiting.map((call) => <AskBar key={call.id} call={call} onAnswer={answer} />)}
          {question && waiting.length === 0 && (
            <div className="ask" role="group" aria-label="Question from Zwans">
              <div className="ask-reason">{question.question}</div>
              {question.options.length > 0 && (
                <div className="row">
                  {question.options.map((option, i) => (
                    <button
                      key={option}
                      className={i === 0 ? "button button-primary" : "button"}
                      onClick={() => answerQuestion(option)}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              )}
              <p className="muted small" style={{ margin: "8px 0 0" }}>
                {question.options.length > 0 ? "Or type your own answer below." : "Type your answer below."}
              </p>
            </div>
          )}
          {!running && connection === "open" && !question && waiting.length === 0 && !draft && steps.length > 0 && (
            <div className="next-steps" role="group" aria-label="Suggested next steps">
              {steps.map((step) => (
                <button key={step} className="next-step" onClick={() => prompt(step)}>
                  {step}
                </button>
              ))}
            </div>
          )}
          <div className="composer-field" data-waiting={waiting.length > 0 || Boolean(question) || undefined}>
          {attached.length > 0 && (
            <div className="attachments" aria-label="Attached files">
              {attached.map((a) => (
                <FileChip
                  key={a.key}
                  name={a.name}
                  kind={a.kind}
                  size={a.size}
                  how={a.upload?.how}
                  thumbnail={a.image?.url}
                  busy={a.busy}
                  onRemove={() => setAttached((previous) => previous.filter((b) => b.key !== a.key))}
                />
              ))}
            </div>
          )}
          <textarea
            ref={composer}
            className="textarea"
            rows={1}
            placeholder={
              question && waiting.length === 0
                ? "Type your answer. Enter sends it."
                : waiting.length
                  ? running
                    ? "Answer the question above first."
                    : "Answer above. If you send a message instead, it isn't run."
                  : running
                  ? "Steer Zwans: what you send now reaches it at its next step."
                  : status?.chat
                    ? "Ask Zwans anything. Enter sends, Shift+Enter adds a line."
                    : planning
                      ? planned
                        ? "Reply to change the plan, or carry it out above."
                        : "Describe the task. Zwans plans it before changing anything."
                      : "Message Zwans. Enter sends, Shift+Enter adds a line."
            }
            aria-label="Message Zwans"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onPaste={(e) => {
              const files = Array.from(e.clipboardData.files);
              if (!files.length) return;
              // Text copied from a document or a spreadsheet can come with a picture of
              // itself; then the text is what was meant.
              const text = e.clipboardData.getData("text/plain");
              if (text && files.every((f) => f.type.startsWith("image/"))) return;
              e.preventDefault();
              void attach(files);
            }}
            onKeyDown={(e) => {
              if (e.key === "Tab" && menu.length > 0 && menu[0]) {
                e.preventDefault();
                setDraft(`/${menu[0].name} `);
                return;
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (question && waiting.length === 0) answerQuestion(draft);
                else if (!running) prompt(draft);
                else if (waiting.length === 0 && attached.length === 0) prompt(draft); // steers the turn
              }
            }}
            disabled={connection !== "open"}
          />
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            onChange={(e) => {
              if (e.target.files) void attach(Array.from(e.target.files));
              e.target.value = "";
            }}
          />
          <div className="composer-foot">
            <button
              className="button button-quiet icon-button"
              onClick={() => picker.current?.click()}
              disabled={connection !== "open"}
              aria-label="Attach files"
              title="Attach files: images, PDFs, documents, data, code, audio, video or archives (or paste or drop them here)"
            >
              <Paperclip size={15} aria-hidden="true" />
            </button>
            {planAllowed && (
              <button
                className="button button-quiet icon-button plan-toggle"
                onClick={() => send({ type: "plan", on: !planning })}
                disabled={connection !== "open" || running}
                aria-pressed={planning}
                aria-label="Plan mode"
                title={
                  planning
                    ? "Leave plan mode: changes are judged by the permissions again"
                    : "Plan mode: Zwans looks and proposes a plan, and nothing changes until you approve it"
                }
              >
                <ListChecks size={15} aria-hidden="true" />
              </button>
            )}
            {status && !status.demo && (
              <div className="mode-toggle" role="radiogroup" aria-label="Permissions">
                {MODE_CHOICES.map((choice) => (
                  <button
                    key={choice.id}
                    role="radio"
                    aria-checked={status.mode === choice.id}
                    className={status.mode === choice.id ? "on" : undefined}
                    disabled={connection !== "open"}
                    title={choice.about}
                    onClick={() => status.mode !== choice.id && send({ type: "mode", mode: choice.id })}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>
            )}
            <span className="muted small composer-state">
              {connection === "connecting"
                ? "Connecting…"
                : waiting.length || question
                  ? "Waiting for your answer."
                  : running
                    ? "Working…"
                    : connection === "open"
                      ? "Ready."
                      : ""}
            </span>
            {nextDemoPrompt && !draft && (
              <button className="chip" onClick={() => prompt(nextDemoPrompt)} title="The demo is scripted for this">
                {nextDemoPrompt}
              </button>
            )}
            <span style={{ flex: 1 }} />
            {running && draft.trim() && waiting.length === 0 && !question && attached.length === 0 && (
              <button
                className="button button-primary steer-send"
                onClick={() => prompt(draft)}
                disabled={connection !== "open"}
                title="Send it to Zwans now: it reads it at its next step, without stopping"
              >
                <CornerDownRight size={13} aria-hidden="true" />
                Steer
              </button>
            )}
            {running ? (
              <button className="button button-danger stop-button" onClick={() => send({ type: "interrupt" })}>
                <Square size={12} aria-hidden="true" />
                Stop
              </button>
            ) : (
              <button
                className="button button-primary icon-button"
                onClick={() => prompt(draft)}
                disabled={connection !== "open" || (!draft.trim() && attached.length === 0) || attached.some((a) => a.busy)}
                aria-label="Send"
              >
                <ArrowUp size={16} aria-hidden="true" />
              </button>
            )}
          </div>
          </div>
        </div>
      </div>
      {hasPane && paneOpen && (
        <SidePane
          key={id}
          state={pane}
          onChange={updatePane}
          onResizeFrame={followWhileResizing}
          hood={<UnderTheHood data={hood} status={status} onOpen={openTab} />}
          changes={
            <ChangesPanel
              data={changes}
              undoable={undoable}
              onUndo={connection === "open" && !running ? setUndoing : undefined}
              sessionId={status?.demo || status?.chat ? undefined : id}
              canShip={connection === "open" && !running}
            />
          }
          activity={
            <ActivityPanel
              status={status}
              environment={environment?.id === id ? environment.found : null}
              environmentProblem={environmentProblem?.id === id ? environmentProblem.text : null}
              entries={entries}
              onStop={connection === "open" && !status?.demo ? stopJob : undefined}
              onSignIn={connection === "open" ? signIn : undefined}
            />
          }
          terminal={
            terminalAllowed && status ? (
              <TerminalPanel
                key={id}
                sessionId={id}
                folder={status.workspace}
                shown={paneOpen && pane.active === TERMINAL}
                typed={typed?.id === id ? typed : null}
              />
            ) : undefined
          }
          changed={changes?.changes.length ?? 0}
          running={runningCount(entries)}
          fileChanges={changedFiles}
        />
      )}
    </div>
    </TypeInTerminal.Provider>
  );
}

function UndoConfirm(props: {
  turn: number;
  files: FileChange[];
  busy: boolean;
  onUndo: () => void;
  onCancel: () => void;
}) {
  const { turn, files, busy, onUndo, onCancel } = props;
  const shown = files.slice(0, 6);
  return (
    <div className="ask" role="group" aria-label="Undo">
      <div className="ask-reason">
        Undo turn {turn} and everything after it? The conversation goes back to before it, and its prompt comes
        back to edit.
      </div>
      {files.length > 0 ? (
        <ul className="small mono">
          {shown.map((f) => (
            <li key={f.path}>
              {f.status === "added" ? "remove " : "restore "}
              {f.path}
            </li>
          ))}
          {files.length > shown.length && <li>and {files.length - shown.length} more</li>}
        </ul>
      ) : (
        <p className="muted small">No files in the workspace changed since then.</p>
      )}
      <p className="muted small">Changes outside the workspace, such as commands&apos; side effects, stay.</p>
      <div className="row">
        <button className="button button-danger" onClick={onUndo} disabled={busy}>
          <RotateCcw size={13} aria-hidden="true" />
          {busy ? "Undoing…" : "Undo"}
        </button>
        <button className="button" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </div>
  );
}
