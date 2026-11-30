import { describe, expect, it } from "vitest";
import { budgetLevel, describeAgents, fromFiles, loopState, matching, parseCommand } from "./commands";

describe("parseCommand", () => {
  it("reads /loop and /budget, and leaves paths and plain messages to the model", () => {
    expect(parseCommand("/loop until pytest -q")).toEqual({ name: "loop", argument: "until pytest -q" });
    expect(parseCommand("  /budget $2 ")).toEqual({ name: "budget", argument: "$2" });
    expect(parseCommand("/budget")).toEqual({ name: "budget", argument: "" });
    expect(parseCommand("/plan add a cache")).toEqual({ name: "plan", argument: "add a cache" });
    expect(parseCommand("/go")).toEqual({ name: "go", argument: "" });
    expect(parseCommand("/compact")).toEqual({ name: "compact", argument: "" });
    expect(parseCommand("/agent reviewer")).toEqual({ name: "agent", argument: "reviewer" });
    expect(parseCommand("/frobnicate")).toEqual({ name: "unknown", typed: "/frobnicate" });
    expect(parseCommand("/etc/hosts is wrong")).toBeNull();
    expect(parseCommand("fix /loop handling")).toBeNull();
  });

  it("offers the commands that start with what's typed", () => {
    expect(matching("/").map((c) => c.name)).toEqual(["loop", "budget", "plan", "go", "compact", "agent"]);
    expect(matching("/bu").map((c) => c.name)).toEqual(["budget"]);
    expect(matching("/loop until")).toEqual([]);
    expect(matching("hello")).toEqual([]);
  });
});

describe("loopState", () => {
  it("follows the latest loop's checks to its end", () => {
    const events = [
      { type: "loop_checked", check: "pytest", round: 0, rounds: 5, passed: false },
      { type: "turn_started", prompt: "x" },
      { type: "loop_checked", check: "pytest", round: 1, rounds: 5, passed: false },
    ];
    expect(loopState(events)).toEqual({ check: "pytest", round: 1, rounds: 5, active: true, lastFailed: true });
    expect(loopState([...events, { type: "loop_ended", reason: "rounds" }])?.active).toBe(false);
    expect(loopState([])).toBeNull();
  });
});

it("says how close a session is to its budget", () => {
  expect([budgetLevel(0.5, 2), budgetLevel(1.7, 2), budgetLevel(2, 2)]).toEqual(["ok", "near", "spent"]);
});

describe("commands from files", () => {
  const custom = fromFiles([
    { name: "fix-lint", description: "Fix the lint", args: "[path]", scope: "project", check: "ruff check ." },
    { name: "explain", description: "Explain it", args: "", scope: "user", check: "" },
  ]);

  it("are commands only once a file defines them", () => {
    expect(parseCommand("/fix-lint src", custom)).toEqual({ name: "custom", command: "fix-lint", argument: "src" });
    expect(parseCommand("/explain", custom)).toEqual({ name: "custom", command: "explain", argument: "" });
    expect(parseCommand("/explain")).toEqual({ name: "unknown", typed: "/explain" });
    expect(parseCommand("/loop until x", custom)).toEqual({ name: "loop", argument: "until x" });
  });

  it("show in the menu after Zwans's own, with where they came from", () => {
    expect(matching("/", custom).map((c) => c.name)).toEqual(["loop", "budget", "plan", "go", "compact", "agent", "fix-lint", "explain"]);
    expect(matching("/fi", custom)).toMatchObject([{ name: "fix-lint", scope: "project", check: "ruff check ." }]);
    expect(matching("/ex", custom)[0]?.check).toBeUndefined();
  });
});

describe("describeAgents", () => {
  it("lists the agent types, marking the one that's on", () => {
    const agents = [
      { name: "explore", description: "Finds things." },
      { name: "reviewer", description: "Reviews a change." },
    ];
    expect(describeAgents(agents, "reviewer")).toBe(
      "explore: Finds things. · * reviewer: Reviews a change. — /agent <name> works as one, /agent off goes back.",
    );
    expect(describeAgents([], null)).toBe("There are no agent types here: add one in .zwans/agents/.");
  });
});
