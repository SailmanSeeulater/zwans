/**
 * Races: one task given to two models at once, each in its own copy of the project. These
 * helpers say where each side stands, what each did when (for the track above the two
 * conversations), what the race came to, and how its money splits between them.
 */
import type { RawEvent } from "./events";
import { todosOf, TODO_TOOL } from "./todos";
import { elapsed } from "./working";

export const LETTERS = ["A", "B"] as const;

export type LaneState = "working" | "waiting" | "done" | "budget" | "stopped" | "error" | "starting";

/** Where one side of a race stands, from its session's status and events. */
export function laneState(running: boolean, waiting: boolean, events: RawEvent[]): LaneState {
  if (waiting) return "waiting";
  if (running) return "working";
  const ended = [...events].reverse().find((event) => event.type === "turn_ended");
  if (!ended) return "starting";
  switch (ended.stop_reason) {
    case "budget":
      return "budget";
    case "interrupted":
      return "stopped";
    case "error":
    case "refusal":
      return "error";
    default:
      return "done";
  }
}

export const STATE_LABELS: Record<LaneState, string> = {
  working: "Working",
  waiting: "Waiting for you",
  done: "Done",
  budget: "Out of budget",
  stopped: "Stopped",
  error: "Hit an error",
  starting: "Starting",
};

/** Each side's share of the bar under a race: of its budget when it has one, else of what
 * both have spent, so the two segments always fit. */
export function shares(spent: number[], budget: number | null | undefined): number[] {
  const total = spent.reduce((sum, n) => sum + n, 0);
  const whole = budget && budget > 0 ? Math.max(budget, total) : total;
  if (whole <= 0) return spent.map(() => 0);
  return spent.map((n) => n / whole);
}

/** "$0.50" → 0.5; "", "off" and "none" → null; anything else → NaN, to be refused. */
export function readBudget(text: string): number | null {
  const trimmed = text.trim().replace(/^\$/, "");
  if (!trimmed || /^(off|none)$/i.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value > 0 ? value : NaN;
}

/** A side as people read it: its model, and its agent type when it has one. */
export function sideLabel(model: string, agent: string | undefined): string {
  return agent ? `${model} as ${agent}` : model;
}

export type CheckState = "none" | "pending" | "passed" | "failed" | "timed-out";

/** What a race's check says about one side: nothing without a check, pending until it ran. */
export function checkState(check: string | undefined, checked: { exit_code: number | null } | null): CheckState {
  if (!check) return "none";
  if (!checked) return "pending";
  if (checked.exit_code === null) return "timed-out";
  return checked.exit_code === 0 ? "passed" : "failed";
}

// -- the track: both sides on one clock

/** What one side did, and when, in ms. Only its first turn is the race: a side can be given
 * more turns afterwards, and those don't move its finish. */
export interface Run {
  start: number | null;
  end: number | null;
  /** It got to the end of its turn, rather than being stopped, failing or running out. */
  crossed: boolean;
  /** When it made each of its tool calls. */
  steps: number[];
  /** When it sat waiting for the person's answer; `to` is null while it still does. */
  waits: { from: number; to: number | null }[];
  /** Its own to-do list, when it keeps one: the only measure of how far along it is. */
  todo: { done: number; total: number } | null;
}

export const NO_RUN: Run = { start: null, end: null, crossed: false, steps: [], waits: [], todo: null };

export function runOf(events: RawEvent[]): Run {
  const run: Run = { ...NO_RUN, steps: [], waits: [] };
  const open = new Set<string>(); // the questions nobody has answered yet
  const lists = new Map<string, NonNullable<Run["todo"]>>(); // to-do lists asked to be saved
  const closeWait = (at: number) => {
    const last = run.waits.at(-1);
    if (last && last.to === null) last.to = at;
  };
  const ask = (id: string, at: number) => {
    if (open.size === 0) run.waits.push({ from: at, to: null });
    open.add(id);
  };
  for (const event of events) {
    const at = event.time ? Date.parse(event.time) : NaN;
    if (Number.isNaN(at)) continue;
    const id = String(event.call_id ?? "");
    if (event.type === "turn_started") run.start ??= at;
    if (run.start === null) continue;
    if (event.type === "tool_call_requested") {
      run.steps.push(at);
      if (event.name === "AskUser") ask(id, at);
      if (event.name === TODO_TOOL) {
        const todos = todosOf({ args: (event.args ?? {}) as Record<string, unknown> });
        if (todos.length) lists.set(id, { done: todos.filter((t) => t.status === "completed").length, total: todos.length });
      }
    } else if (event.type === "permission_requested") ask(id, at);
    else if (event.type === "permission_resolved" || event.type === "permission_denied" || event.type === "tool_result") {
      if (open.delete(id) && open.size === 0) closeWait(at);
      if (event.type === "tool_result" && !event.is_error) run.todo = lists.get(id) ?? run.todo; // a refused list isn't its list
    } else if (event.type === "turn_ended") {
      closeWait(at);
      run.end = at;
      run.crossed = laneState(false, false, [event]) === "done";
      break;
    }
  }
  return run;
}

/** How long a side sat waiting for the person, in ms. */
export function waited(run: Run, now: number): number {
  return run.waits.reduce((sum, wait) => sum + Math.max(0, (wait.to ?? now) - wait.from), 0);
}

const SPANS = [15, 30, 60, 120, 300, 600, 1200, 1800, 3600].map((s) => s * 1000);

/** How much time the track is long: a round number with some road ahead while either side
 * runs, so the heads move along it, and exactly the longer run once both are over. */
export function trackSpan(longest: number, running: boolean): number {
  if (!running) return Math.max(longest, 1);
  const hour = 3_600_000;
  return SPANS.find((span) => span >= longest * 1.08) ?? Math.ceil((longest * 1.08) / hour) * hour;
}

/** The side that crossed first, or null while none has, or when it was a dead heat. */
export function firstAcross(runs: Run[]): number | null {
  let first: number | null = null;
  let tied = false;
  runs.forEach((run, i) => {
    if (!run.crossed || run.end === null) return;
    const best = first === null ? null : runs[first]!.end!;
    if (best === null || run.end < best) [first, tied] = [i, false];
    else if (run.end === best) tied = true;
  });
  return tied ? null : first;
}

export interface Side {
  state: LaneState;
  check: CheckState;
  run: Run;
}

/** What the race has come to, in a line, and the side that line favours, if it favours one.
 * It leans only on what was measured: a passed check, or being the only one to finish. Being
 * first says nothing about being right, so on its own it's told but not taken as a win. */
export function verdict(sides: Side[]): { text: string; lean: number | null } {
  const [a, b] = sides;
  if (!a || !b) return { text: "", lean: null };
  const going = (side: Side) => side.state === "working" || side.state === "waiting" || side.state === "starting";
  const waiting = sides.flatMap((side, i) => (side.state === "waiting" ? [LETTERS[i]!] : []));
  const first = firstAcross(sides.map((side) => side.run));

  if (going(a) || going(b)) {
    if (waiting.length === 2) return { text: "Both are waiting for you.", lean: null };
    if (waiting.length === 1) return { text: `${waiting[0]} is waiting for you.`, lean: null };
    if (!going(a) || !going(b)) {
      const over = going(a) ? 1 : 0;
      const how = sides[over]!.run.crossed ? "is across" : "is out";
      return { text: `${LETTERS[over]} ${how}. ${LETTERS[1 - over]} is still going.`, lean: null };
    }
    const ahead = leader(a.run, b.run);
    if (ahead === null) return { text: a.state === "starting" || b.state === "starting" ? "Starting." : "Both are working.", lean: null };
    const [front, back] = [sides[ahead]!.run.todo!, sides[1 - ahead]!.run.todo!];
    return {
      text: `${LETTERS[ahead]} is ahead: ${front.done} of ${front.total} done, to ${LETTERS[1 - ahead]}'s ${back.done} of ${back.total}.`,
      lean: null,
    };
  }

  const passed = sides.flatMap((side, i) => (side.check === "passed" ? [i] : []));
  const judged = sides.every((side) => side.check !== "none" && side.check !== "pending");
  if (judged && passed.length === 1) {
    return { text: `${LETTERS[passed[0]!]} passed the check. ${LETTERS[1 - passed[0]!]} didn't.`, lean: passed[0]! };
  }
  if (judged && passed.length === 0) return { text: "Neither passed the check.", lean: null };
  const lead = judged ? "Both passed the check. " : "";
  if (a.run.crossed && b.run.crossed) {
    if (first === null) return { text: `${lead}A dead heat.`, lean: null };
    const gap = Math.abs(a.run.end! - b.run.end!);
    // The later side may only be later because it had to wait for an answer.
    const late = waited(sides[1 - first]!.run, 0) - waited(sides[first]!.run, 0);
    const excuse = late >= gap / 2 && late >= 1000 ? ` ${LETTERS[1 - first]} waited ${elapsed(late / 1000)} for you.` : "";
    return { text: `${lead}${LETTERS[first]} was first${gap >= 1000 ? `, by ${elapsed(gap / 1000)}` : ", by a hair"}.${excuse}`, lean: null };
  }
  if (first !== null) return { text: `${lead}Only ${LETTERS[first]} finished.`, lean: first };
  return { text: a.run.end === null && b.run.end === null ? "" : `${lead}Neither finished.`, lean: null };
}

/** The side further down its own to-do list, when both keep one and they differ. */
export function leader(a: Run, b: Run): number | null {
  if (!a.todo || !b.todo) return null;
  const by = a.todo.done / a.todo.total - b.todo.done / b.todo.total;
  return by === 0 ? null : by > 0 ? 0 : 1;
}

/** When something happened, as people say it: "just now", "12m ago", "3h ago", "Dec 4". */
export function ago(iso: string, now: number): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const minutes = Math.floor((now - then) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 60 * 24) return `${Math.floor(minutes / 60)}h ago`;
  if (minutes < 60 * 24 * 7) return `${Math.floor(minutes / (60 * 24))}d ago`;
  return new Date(then).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
