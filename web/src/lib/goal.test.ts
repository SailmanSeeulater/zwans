import { describe, expect, it } from "vitest";
import type { GoalInfo } from "./api";
import { describeGoal, goalRounds } from "./goal";

const goal: GoalInfo = {
  objective: "Port the CLI",
  status: "active",
  reason: "",
  rounds_used: 1,
  max_rounds: 10,
};

describe("describeGoal", () => {
  it("says there's none, and how to set one", () => {
    expect(describeGoal(null)).toMatch(/^No goal\. \/goal <objective>/);
  });

  it("gives the objective, its state, its rounds and what to do next", () => {
    expect(goalRounds(goal)).toBe("1 round so far, up to 10 a run");
    expect(describeGoal(goal)).toBe(
      "Goal (active): Port the CLI — 1 round so far, up to 10 a run. /goal pause stops it; /goal clear drops it.",
    );
    expect(describeGoal({ ...goal, status: "paused", rounds_used: 4 })).toContain("4 rounds so far");
    expect(describeGoal({ ...goal, status: "blocked", reason: "Needs a key." })).toContain(
      "Blocked: Needs a key. /goal <objective> sets a new one.",
    );
  });
});
