import { describe, expect, it } from "vitest";
import { budgetLevel, describeAgents, fromFiles, loopState, matching, parseCommand, parseFork, runsAs } from "./commands";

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

  it("reads /btw and its question", () => {
    expect(parseCommand("/btw why that file?")).toEqual({ name: "btw", argument: "why that file?" });
    expect(parseCommand("/btw")).toEqual({ name: "btw", argument: "" });
    expect(matching("/bt").map((c) => c.name)).toEqual(["btw"]);
  });

  it("offers the commands that start with what's typed", () => {
    expect(matching("/").map((c) => c.name)).toEqual([
      "loop",
      "budget",
      "plan",
      "go",
      "compact",
      "btw",
      "agent",
      "undo",
      "redo",
      "fork",
      "goal",
      "study",
    ]);
    expect(matching("/bu").map((c) => c.name)).toEqual(["budget"]);
    expect(matching("/loop until")).toEqual([]);
    expect(matching("hello")).toEqual([]);
  });
});

describe("undo, redo and fork", () => {
  it("are Zwans's own commands, and /fork reads a turn and --keep-files", () => {
    expect(parseCommand("/undo")).toEqual({ name: "undo", argument: "" });
    expect(parseCommand("/redo")).toEqual({ name: "redo", argument: "" });
    expect(parseCommand("/fork 3 --keep-files")).toEqual({ name: "fork", argument: "3 --keep-files" });
    expect(parseFork("")).toEqual({ turn: null, files: true });
    expect(parseFork("3")).toEqual({ turn: 3, files: true });
    expect(parseFork("--keep-files 2")).toEqual({ turn: 2, files: false });
    expect(parseFork("three")).toBeNull();
    expect(parseFork("1 2")).toBeNull();
  });

  it("says how a file's command runs, from its header", () => {
    expect(runsAs({ agent: "reviewer", model: "claude-haiku-5-5" })).toBe("as reviewer, on claude-haiku-5-5");
    expect(runsAs({ subagent: true })).toBe("by a subagent");
    expect(runsAs({})).toBeUndefined();
  });
});

describe("loopState", () => {
  it("follows the latest loop's checks to its end", () => {
    const events = [
      { type: "loop_checked", check: "pytest", round: 0, rounds: 5, passed: false },
      { type: "turn_started", prompt: "x" },
      { type: "loop_checked", check: "pytest", round: 1, rounds: 5, passed: false },
    ];
    expect(loopState(events)).toEqual({
      check: "pytest",
      round: 1,
      rounds: 5,
      active: true,
      lastFailed: true,
      fresh: false,
    });
    const fresh = events.map((e) => (e.type === "loop_checked" ? { ...e, fresh: true } : e));
    expect(loopState(fresh)?.fresh).toBe(true);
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
    expect(matching("/", custom).map((c) => c.name)).toEqual(["loop", "budget", "plan", "go", "compact", "btw", "agent", "undo", "redo", "fork", "goal", "study", "fix-lint", "explain"]);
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
