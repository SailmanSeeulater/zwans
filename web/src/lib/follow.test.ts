import { describe, expect, it } from "vitest";
import type { FollowInfo } from "./api";
import { followCost, followHeading } from "./follow";

const watching: FollowInfo = {
  url: "https://github.com/o/r/pull/7",
  number: 7,
  state: "watching",
  line: "waiting for CI, 1 of 3 done",
  round: 0,
  rounds: 5,
  dollars: 0,
  reason: "",
  summary: "",
};

describe("following a pull request", () => {
  it("says what it has used once a round has run", () => {
    expect(followCost(watching)).toBe("");
    expect(followCost({ ...watching, round: 2, dollars: 0.314 })).toBe("round 2 of 5, $0.31");
  });

  it("says how it ended", () => {
    expect(followHeading(watching)).toBe("");
    expect(followHeading({ ...watching, state: "ended", reason: "green" })).toBe("is green");
    expect(followHeading({ ...watching, state: "ended", reason: "stuck" })).toBe("isn't done");
  });
});
