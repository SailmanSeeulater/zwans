import { describe, expect, it } from "vitest";
import type { RawEvent } from "./events";
import {
  ago,
  checkState,
  firstAcross,
  laneState,
  readBudget,
  runOf,
  shares,
  sideLabel,
  trackSpan,
  verdict,
  waited,
  type CheckState,
  type LaneState,
  type Run,
} from "./race";

describe("laneState", () => {
  it("puts a question first, then work, then how the last turn ended", () => {
    expect(laneState(true, true, [])).toBe("waiting");
    expect(laneState(true, false, [])).toBe("working");
    expect(laneState(false, false, [])).toBe("starting");
    expect(laneState(false, false, [{ type: "turn_ended", stop_reason: "end_turn" }])).toBe("done");
    expect(
      laneState(false, false, [
        { type: "turn_ended", stop_reason: "end_turn" },
        { type: "turn_ended", stop_reason: "budget" },
      ]),
    ).toBe("budget");
  });
});

describe("shares", () => {
  it("measures against the budget, or against what was spent when there's none", () => {
    expect(shares([1, 1.5], 5)).toEqual([0.2, 0.3]);
    expect(shares([1, 3], null)).toEqual([0.25, 0.75]);
    expect(shares([0, 0], null)).toEqual([0, 0]);
  });

  it("still fits once the spending passes the budget", () => {
    const [a, b] = shares([3, 3], 5);
    expect((a ?? 0) + (b ?? 0)).toBeCloseTo(1);
  });
});

describe("readBudget", () => {
  it("reads dollars, and none for blank or off", () => {
    expect(readBudget("$5")).toBe(5);
    expect(readBudget("0.50")).toBe(0.5);
    expect(readBudget("")).toBeNull();
    expect(readBudget("off")).toBeNull();
    expect(readBudget("-1")).toBeNaN();
    expect(readBudget("lots")).toBeNaN();
  });
});

describe("sideLabel", () => {
  it("names the agent type after the model when the side has one", () => {
    expect(sideLabel("claude-opus-5-5", "reviewer")).toBe("claude-opus-5-5 as reviewer");
    expect(sideLabel("claude-opus-5-5", "")).toBe("claude-opus-5-5");
    expect(sideLabel("claude-opus-5-5", undefined)).toBe("claude-opus-5-5");
  });
});

describe("checkState", () => {
  it("is pending until the check ran, then says how it went", () => {
    expect(checkState("", null)).toBe("none");
    expect(checkState("pytest -q", null)).toBe("pending");
    expect(checkState("pytest -q", { exit_code: 0 })).toBe("passed");
    expect(checkState("pytest -q", { exit_code: 1 })).toBe("failed");
    expect(checkState("pytest -q", { exit_code: null })).toBe("timed-out");
  });
});

const T0 = Date.parse("2026-01-01T00:00:00Z");
const at = (seconds: number, type: string, rest: Record<string, unknown> = {}): RawEvent => ({
  type,
  time: new Date(T0 + seconds * 1000).toISOString(),
  ...rest,
});
const todo = (...states: string[]) => ({ call_id: "t", name: "TodoWrite", args: { todos: states.map((status) => ({ content: "x", status })) } });

describe("runOf", () => {
  it("times the first turn only: its steps, its end, and how far down its list it is", () => {
    const run = runOf([
      at(0, "turn_started"),
      at(2, "tool_call_requested", todo("completed", "pending")),
      at(2.1, "tool_result", { call_id: "t", is_error: false }),
      at(5, "tool_call_requested", { call_id: "e", name: "Edit" }),
      at(6, "tool_call_requested", { ...todo("completed", "completed"), call_id: "refused" }),
      at(6.1, "tool_result", { call_id: "refused", is_error: true }),
      at(9, "turn_ended", { stop_reason: "end_turn" }),
      at(50, "turn_started"),
      at(60, "turn_ended", { stop_reason: "error" }),
    ]);
    expect(run.steps).toEqual([T0 + 2000, T0 + 5000, T0 + 6000]);
    expect([run.end, run.crossed]).toEqual([T0 + 9000, true]);
    expect(run.todo).toEqual({ done: 1, total: 2 });
  });

  it("counts the time it waited for the person once, however many questions were open", () => {
    const events = [
      at(0, "turn_started"),
      at(1, "permission_requested", { call_id: "a" }),
      at(2, "permission_requested", { call_id: "b" }),
      at(4, "permission_resolved", { call_id: "a" }),
      at(6, "permission_resolved", { call_id: "b" }),
      at(10, "tool_call_requested", { call_id: "q", name: "AskUser" }),
    ];
    const run = runOf(events);
    expect(run.waits.map((w) => w.to === null)).toEqual([false, true]);
    expect(waited(run, T0 + 13_000)).toBe(8000);
  });

  it("isn't across when it was stopped, or when its events carry no times", () => {
    expect(runOf([at(0, "turn_started"), at(3, "turn_ended", { stop_reason: "interrupted" })]).crossed).toBe(false);
    expect(runOf([{ type: "turn_started" }, { type: "turn_ended", stop_reason: "end_turn" }]).start).toBeNull();
  });
});

describe("trackSpan", () => {
  it("leaves road ahead while a side runs, and fits the longer run once both are over", () => {
    expect(trackSpan(4_000, true)).toBe(15_000);
    expect(trackSpan(14_500, true)).toBe(30_000);
    expect(trackSpan(4 * 3_600_000, true)).toBe(5 * 3_600_000);
    expect(trackSpan(42_000, false)).toBe(42_000);
  });
});

describe("verdict", () => {
  const run = (end: number | null, over: Partial<Run> = {}): Run => ({
    start: T0,
    end: end === null ? null : T0 + end * 1000,
    crossed: end !== null,
    steps: [],
    waits: [],
    todo: null,
    ...over,
  });
  const side = (state: LaneState, r: Run, check: CheckState = "none") => ({ state, run: r, check });

  it("says who's ahead only when both keep a list", () => {
    const [a, b] = [run(null, { todo: { done: 1, total: 4 } }), run(null, { todo: { done: 2, total: 3 } })];
    expect(verdict([side("working", a), side("working", b)]).text).toBe("B is ahead: 2 of 3 done, to A's 1 of 4.");
    expect(verdict([side("working", run(null)), side("working", b)]).text).toBe("Both are working.");
  });

  it("puts a side that needs the person first, then who's across", () => {
    expect(verdict([side("waiting", run(null)), side("done", run(9))]).text).toBe("A is waiting for you.");
    expect(verdict([side("working", run(null)), side("done", run(9))]).text).toBe("B is across. A is still going.");
    expect(verdict([side("error", run(3, { crossed: false })), side("working", run(null))]).text).toBe("A is out. B is still going.");
  });

  it("leans on the check, and never on speed alone", () => {
    const ended = (check: CheckState, other: CheckState) => verdict([side("done", run(20), check), side("done", run(9), other)]);
    expect(ended("passed", "failed")).toEqual({ text: "A passed the check. B didn't.", lean: 0 });
    expect(ended("failed", "timed-out")).toEqual({ text: "Neither passed the check.", lean: null });
    expect(ended("passed", "passed")).toEqual({ text: "Both passed the check. B was first, by 11s.", lean: null });
    expect(ended("none", "none")).toEqual({ text: "B was first, by 11s.", lean: null });
    expect(verdict([side("done", run(20)), side("budget", run(9, { crossed: false }))])).toEqual({ text: "Only A finished.", lean: 0 });
  });

  it("says so when the later side was later because it waited for an answer", () => {
    const slow = run(20, { waits: [{ from: T0 + 2000, to: T0 + 12_000 }] });
    expect(verdict([side("done", slow), side("done", run(9))]).text).toBe("B was first, by 11s. A waited 10s for you.");
  });

  it("calls a dead heat one", () => {
    expect(firstAcross([run(9), run(9)])).toBeNull();
    expect(verdict([side("done", run(9)), side("done", run(9))]).text).toBe("A dead heat.");
  });
});

describe("ago", () => {
  it("reads as people say it", () => {
    const now = Date.parse("2026-01-10T12:00:00Z");
    expect(ago("2026-01-10T11:59:40Z", now)).toBe("just now");
    expect(ago("2026-01-10T11:48:00Z", now)).toBe("12m ago");
    expect(ago("2026-01-10T09:00:00Z", now)).toBe("3h ago");
    expect(ago("2026-01-08T09:00:00Z", now)).toBe("2d ago");
    expect(ago("", now)).toBe("");
  });
});
