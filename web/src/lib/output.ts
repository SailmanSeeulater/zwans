/**
 * The Activity tab's Output list: what the session's commands print while they run, its
 * background jobs, and the commands it has run before.
 *
 * The server streams a running command's output, and a background job's, over the session's
 * socket as messages it never stores (command_output, command_done, job_output). They are
 * kept here, apart from the events that make the conversation, and joined with the Bash
 * calls in the turns, so a command that ran before this page opened still shows, from its
 * tool result.
 */
import type { JobInfo } from "./api";
import type { ToolCall, Turn } from "./events";

/** The most text kept for one command or job: its end, which is what matters most. */
export const MAX_TEXT = 200_000;
/** The most rows the Output list shows. */
export const MAX_ENTRIES = 30;
/** How many finished commands' live text is kept; older ones fall back to their result. */
const KEEP_CALLS = 60;

const MESSAGES = new Set(["command_output", "command_done", "job_output"]);

/** A foreground command's live output, as the server streamed it. */
export interface LiveCommand {
  command: string;
  text: string;
  done: boolean;
  exitCode: number | null;
  timedOut: boolean;
  /** When its first output arrived here, and when it ended, in ms. */
  startedAt: number;
  endedAt: number | null;
}

export interface OutputState {
  calls: Record<string, LiveCommand>;
  /** Call ids in the order they first arrived, to know which to forget first. */
  order: string[];
  /** Each background job's output, by its id. */
  jobs: Record<string, string>;
}

export const EMPTY_OUTPUT: OutputState = { calls: {}, order: [], jobs: {} };

export type EntryState = "running" | "ok" | "failed" | "stopped";

/** One row of the Output list. */
export interface Entry {
  /** Stays the same while a command goes from running to finished. */
  key: string;
  kind: "command" | "job";
  /** The tool call's id, or the job's ("bg1"). */
  id: string;
  command: string;
  text: string;
  state: EntryState;
  exitCode: number | null;
  timedOut: boolean;
  /** When it started, in ms, for a running one whose start is known. */
  startedAt: number | null;
  /** How long it took, for a finished one, when that's known. */
  seconds: number | null;
}

/** Whether a socket message is one of the output messages this file keeps. */
export function isOutputMessage(message: { type: string }): boolean {
  return MESSAGES.has(message.type);
}

/** The end of some text, at most MAX_TEXT long, starting at a line where it can. */
export function keepTail(text: string, max = MAX_TEXT): string {
  if (text.length <= max) return text;
  const tail = text.slice(-max);
  const line = tail.indexOf("\n");
  return line >= 0 && line < 1_000 ? tail.slice(line + 1) : tail;
}

const str = (value: unknown): string => (typeof value === "string" ? value : "");

/** The state after one output message. Anything else leaves it as it was. */
export function applyOutput(state: OutputState, message: Record<string, unknown>, now: number): OutputState {
  if (message.type === "job_output") {
    const job = str(message.job);
    if (!job) return state;
    const text = message.replace ? str(message.text) : (state.jobs[job] ?? "") + str(message.text);
    return { ...state, jobs: { ...state.jobs, [job]: keepTail(text) } };
  }
  const id = str(message.call_id);
  if (!id) return state;
  const known = state.calls[id];
  if (message.type === "command_output") {
    const call: LiveCommand = known
      ? { ...known, text: keepTail(known.text + str(message.text)), command: known.command || str(message.command) }
      : {
          command: str(message.command),
          text: keepTail(str(message.text)),
          done: false,
          exitCode: null,
          timedOut: false,
          startedAt: now,
          endedAt: null,
        };
    return withCall(state, id, call);
  }
  if (message.type === "command_done") {
    const exitCode = typeof message.exit_code === "number" ? message.exit_code : null;
    const base: LiveCommand = known ?? {
      command: "",
      text: "",
      done: false,
      exitCode: null,
      timedOut: false,
      startedAt: now,
      endedAt: null,
    };
    return withCall(state, id, { ...base, done: true, exitCode, timedOut: Boolean(message.timed_out), endedAt: now });
  }
  return state;
}

function withCall(state: OutputState, id: string, call: LiveCommand): OutputState {
  const calls = { ...state.calls, [id]: call };
  let order = state.order.includes(id) ? state.order : [...state.order, id];
  // Forget the oldest finished commands' text: their tool results still hold the gist.
  while (order.length > KEEP_CALLS) {
    const oldest = order.find((key) => calls[key]?.done);
    if (!oldest) break;
    delete calls[oldest];
    order = order.filter((key) => key !== oldest);
  }
  return { ...state, calls, order };
}

/** How many commands and jobs are running now: the Activity tab's badge. */
export function runningCount(entries: Entry[]): number {
  return entries.filter((e) => e.state === "running").length;
}

/** Every Bash call in the turns, a subagent's included, in the order they were made. */
function bashCalls(turns: Turn[]): { call: ToolCall; open: boolean }[] {
  const found: { call: ToolCall; open: boolean }[] = [];
  const last = turns.at(-1);
  for (const turn of turns) {
    const open = turn === last && !turn.stop; // the turn still running
    const walk = (call: ToolCall) => {
      if (call.name === "Bash" && !call.args.run_in_background) found.push({ call, open });
      call.subcalls.forEach(walk);
    };
    for (const item of turn.items) if (item.kind === "tool") walk(item.call);
  }
  return found;
}

const EXIT_LINE = /\n?\(exit code (-?\d+)\)\s*$/;
const TIMED_OUT = /\n?Stopped after \d+s because it hadn't finished\.\s*$/;

/** A Bash result split into what the command printed and how it ended. */
export function readResult(content: string): { text: string; exitCode: number | null; timedOut: boolean } {
  const exit = EXIT_LINE.exec(content);
  if (exit) return { text: content.slice(0, exit.index), exitCode: Number(exit[1]), timedOut: false };
  const late = TIMED_OUT.exec(content);
  if (late) return { text: content.slice(0, late.index), exitCode: null, timedOut: true };
  return { text: content, exitCode: null, timedOut: false };
}

/** A call still waiting to be allowed, or refused, hasn't run. */
function mayRun(call: ToolCall): boolean {
  const state = call.permission?.state;
  return state === undefined || state === "allowed";
}

function finishedState(exitCode: number | null, timedOut: boolean, isError: boolean): EntryState {
  if (exitCode === 0) return "ok";
  if (exitCode !== null || timedOut || isError) return "failed";
  return "stopped";
}

function jobEntry(job: JobInfo, text: string, receivedAt: number): Entry {
  // A shell that exited and left what it started running (`npm run dev &`) is running still,
  // and is just the kind of job someone wants to stop.
  const state: EntryState = job.running || job.left_running
    ? "running"
    : job.stopped
      ? "stopped"
      : job.exit_code === 0
        ? "ok"
        : "failed";
  return {
    key: `j:${job.id}`,
    kind: "job",
    id: job.id,
    command: job.command,
    text,
    state,
    exitCode: job.exit_code,
    timedOut: false,
    startedAt: job.running ? receivedAt - job.seconds * 1000 : null,
    seconds: job.running ? null : job.seconds,
  };
}

/**
 * The Output list: running commands first, then the background jobs (running ones first,
 * newest first), then the commands that have finished, newest first; MAX_ENTRIES at most.
 * `jobsAt` is when the status listing the jobs arrived, in ms, to count a running job's time.
 */
export function outputEntries(
  state: OutputState,
  jobs: JobInfo[] | undefined,
  turns: Turn[],
  jobsAt: number,
): Entry[] {
  const running: Entry[] = [];
  const finished: Entry[] = [];
  const seen = new Set<string>();

  for (const { call, open } of bashCalls(turns)) {
    const live = state.calls[call.id];
    const command = String(call.args.command ?? live?.command ?? "");
    seen.add(call.id);
    // The turn's result is the last word: a live entry whose command_done was missed, as
    // across a dropped connection, mustn't read as running for good.
    if (live && !live.done && !call.result) {
      running.push(liveEntry(call.id, { ...live, command }));
    } else if (!live && !call.result) {
      // Running, but silent so far; or waiting for its answer, or cut off with its turn.
      if (open && mayRun(call)) running.push(blankEntry(call.id, command));
    } else if (live) {
      const failed = call.result?.isError ?? false;
      // Without its command_done, how it ended comes from the result instead.
      const ended = live.done ? live : call.result ? readResult(call.result.content) : live;
      finished.push({
        ...liveEntry(call.id, { ...live, command }),
        exitCode: ended.exitCode,
        timedOut: ended.timedOut,
        state: finishedState(ended.exitCode, ended.timedOut, failed && ended.exitCode === null),
        seconds: call.seconds ?? (live.endedAt === null ? null : (live.endedAt - live.startedAt) / 1000),
        startedAt: null,
      });
    } else if (call.result) {
      const read = readResult(call.result.content);
      finished.push({
        key: `c:${call.id}`,
        kind: "command",
        id: call.id,
        command,
        text: read.text,
        state: finishedState(read.exitCode, read.timedOut, call.result.isError),
        exitCode: read.exitCode,
        timedOut: read.timedOut,
        startedAt: null,
        seconds: call.seconds ?? null,
      });
    }
  }
  // Live output for a call the turns don't hold (yet): show it all the same.
  for (const id of state.order) {
    const live = state.calls[id];
    if (!live || seen.has(id)) continue;
    if (!live.done) running.push(liveEntry(id, live));
    else
      finished.push({
        ...liveEntry(id, live),
        state: finishedState(live.exitCode, live.timedOut, false),
        startedAt: null,
        seconds: live.endedAt === null ? null : (live.endedAt - live.startedAt) / 1000,
      });
  }

  const listed = [...(jobs ?? [])].reverse(); // the newest job first
  const background = [
    ...listed.filter((j) => j.running),
    ...listed.filter((j) => !j.running),
  ].map((job) => jobEntry(job, state.jobs[job.id] ?? "", jobsAt));

  return [...running.reverse(), ...background, ...finished.reverse()].slice(0, MAX_ENTRIES);
}

function liveEntry(id: string, live: LiveCommand): Entry {
  return {
    key: `c:${id}`,
    kind: "command",
    id,
    command: live.command,
    text: live.text,
    state: "running",
    exitCode: live.exitCode,
    timedOut: live.timedOut,
    startedAt: live.startedAt,
    seconds: null,
  };
}

function blankEntry(id: string, command: string): Entry {
  return {
    key: `c:${id}`,
    kind: "command",
    id,
    command,
    text: "",
    state: "running",
    exitCode: null,
    timedOut: false,
    startedAt: null,
    seconds: null,
  };
}

// Colours, cursor moves and the like: a terminal's codes, which a <pre> would show as junk.
const ESCAPES = /\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])/g;

/**
 * Output as plain text to show: without a terminal's codes, and with a line a progress bar
 * kept rewriting (with \r) shown as it ended up.
 */
export function plainOutput(text: string): string {
  const clean = text.replace(ESCAPES, "");
  if (!clean.includes("\r")) return clean;
  return clean
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => line.split("\r").filter(Boolean).at(-1) ?? "")
    .join("\n");
}

/** A duration as a short label: "3s", "1m 12s", "2h 5m". */
export function shortDuration(seconds: number): string {
  if (seconds < 10) return `${Math.max(0, seconds).toFixed(1)}s`;
  const whole = Math.round(seconds);
  if (whole < 60) return `${whole}s`;
  if (whole < 3600) return `${Math.floor(whole / 60)}m ${whole % 60}s`;
  return `${Math.floor(whole / 3600)}h ${Math.floor((whole % 3600) / 60)}m`;
}
