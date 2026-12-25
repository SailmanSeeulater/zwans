/** What a working session is doing right now, in a few words, for the line under the
 * conversation, the sidebar's dot and the browser tab. */
import { keyArgument, type RawEvent, type ToolCall, type Turn } from "./events";

export interface Phase {
  verb: string;
  /** What it's being done to: a path, a command, a pattern. */
  detail: string;
}

const VERBS: Record<string, string> = {
  Read: "Reading",
  Outline: "Reading",
  Docs: "Reading the docs",
  Grep: "Searching",
  Glob: "Looking for files",
  References: "Finding references",
  Edit: "Editing",
  MultiEdit: "Editing",
  Write: "Writing",
  Rename: "Renaming",
  Bash: "Running",
  BashOutput: "Checking on",
  KillBash: "Stopping",
  Python: "Running Python",
  RunTests: "Running the tests",
  Diagnostics: "Checking for problems",
  ShowChanges: "Reviewing the changes",
  Task: "Handing off",
  TodoWrite: "Planning",
  Memory: "Remembering",
  Skill: "Using a skill",
  WebFetch: "Fetching",
  GitHub: "Reading on GitHub",
  Study: "Learning",
  Video: "Watching",
  NotebookEdit: "Editing the notebook",
  Logs: "Reading the log",
  Database: "Querying",
  Packages: "Looking up",
  Http: "Requesting",
  Browser: "Using the page",
  Profile: "Profiling",
  Data: "Summarizing data",
  Chart: "Charting",
  GenerateImage: "Making a picture",
  ImageDiff: "Comparing images",
  Archive: "Extracting",
  Imports: "Mapping imports",
  OpenAPI: "Reading the API",
  Cron: "Reading the schedule",
  History: "Reading history",
  Bisect: "Bisecting",
  Benchmark: "Benchmarking",
  Env: "Checking environment variables",
  Audit: "Auditing dependencies",
  Ports: "Checking ports",
  Containers: "Inspecting containers",
  CI: "Reading CI logs",
  Notify: "Notifying",
  WebSearch: "Searching the web",
  ImageSearch: "Finding pictures",
  MakeVideo: "Making a video",
  AskUser: "Asking you",
};

/** Verbs that look, and verbs that put something down. Any other tool runs. */
const LOOKS = /^(Reading|Searching|Looking|Finding|Fetching|Checking|Reviewing|Watching|Comparing|Inspecting|Querying|Mapping)/;
const MAKES = /^(Writing|Editing|Renaming|Making|Charting|Planning|Remembering)/;

export type Mood = "think" | "read" | "write" | "run" | "wait" | "press";

/** How the mark moves for a phase. */
export function moodOf(phase: Phase): Mood {
  if (phase.verb === THINKING.verb) return "think";
  if (phase.verb === COMPACTING.verb) return "press";
  if (phase.verb === "Waiting for you") return "wait";
  if (LOOKS.test(phase.verb)) return "read";
  return MAKES.test(phase.verb) ? "write" : "run";
}

/** While the older messages are being summarized, which the server says (status.compacting). */
export const COMPACTING: Phase = { verb: "Compacting", detail: "" };
const THINKING: Phase = { verb: "Thinking", detail: "" };

export function phaseOfCall(call: ToolCall): Phase {
  if (call.permission?.state === "asking") return { verb: "Waiting for you", detail: "" };
  // A subagent's latest unfinished call says more than "Handing off".
  const inner = call.subcalls.findLast((sub) => !sub.result);
  if (inner) return phaseOfCall(inner);
  return { verb: VERBS[call.name] ?? `Using ${call.name}`, detail: keyArgument(call) };
}

/** The phase a running turn is in, from the last thing in it: a call still running names
 * itself, text still arriving is "Writing", and anything finished means the model is
 * thinking about what comes next. A turn that has ended isn't the one running: until the
 * next one's first event arrives, a call it was cut off in the middle of would otherwise
 * read as running still. */
export function phaseOf(turns: Turn[]): Phase {
  const turn = turns.at(-1);
  const last = turn?.stop ? undefined : turn?.items.at(-1);
  if (!last) return THINKING;
  if (last.kind === "tool") return last.call.result ? THINKING : phaseOfCall(last.call);
  if (last.kind === "text") return { verb: "Writing", detail: "" };
  return THINKING;
}

/** When the turn that's running began, in ms, or null when the events carry no times or
 * it hasn't begun yet (the last turn has ended and the next one's start isn't in). */
export function turnStartedAt(events: RawEvent[]): number | null {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const event = events[i];
    if (event?.type === "turn_ended") return null;
    if (event?.type !== "turn_started") continue;
    const at = event.time ? Date.parse(event.time) : NaN;
    return Number.isNaN(at) ? null : at;
  }
  return null;
}

/** 7 → "7s", 65 → "1m 05s", 3700 → "1h 01m". */
export function elapsed(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}m`;
}

export type Liveness = "working" | "waiting" | "idle";

export function livenessOf(status: { running: boolean; waiting_for: string[] } | null | undefined): Liveness {
  if (status?.waiting_for.length) return "waiting"; // even at rest: a scheduled run waits so
  return status?.running ? "working" : "idle";
}

/** The browser tab's title: a mark while it works, a count while it waits for an answer. */
export function tabTitle(title: string, liveness: Liveness, waiting: number): string {
  const name = title ? `${title} · Zwans` : "Zwans";
  if (liveness === "waiting") return `(${Math.max(1, waiting)}) ${name}`;
  return liveness === "working" ? `◌ ${name}` : name;
}
