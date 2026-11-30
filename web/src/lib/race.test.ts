import { describe, expect, it } from "vitest";
import { checkState, laneState, readBudget, shares, sideLabel } from "./race";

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
