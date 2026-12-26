import { describe, expect, it } from "vitest";
import {
  buildTurns,
  canAlwaysAllow,
  diffOf,
  keyArgument,
  nextSteps,
  waitingCalls,
  writeKind,
  type RawEvent,
  type ToolCall,
} from "./events";

describe("buildTurns", () => {
  it("puts an agent type's subagent events under its Task call", () => {
    const turns = buildTurns([
      { type: "turn_started", prompt: "go", turn: 1 },
      { type: "tool_call_requested", call_id: "t1", name: "Task", args: { description: "/scan", agent: "explore" }, by: "zwans" },
      { type: "subagent", task: "explore: /scan", event: { type: "tool_call_requested", call_id: "r1", name: "Read", args: {} } },
    ]);
    const item = turns[0]?.items[0];
    expect(item?.kind).toBe("tool");
    if (item?.kind !== "tool") return;
    expect(item.call.byZwans).toBe(true);
    expect(item.call.subcalls.map((c) => c.name)).toEqual(["Read"]);
  });

  it("puts what was sent mid-turn where the model read it", () => {
    const [turn] = buildTurns([
      { type: "turn_started", prompt: "Write it." },
      { type: "text_delta", text: "Writing." },
      { type: "steered", text: "Use tabs." },
      { type: "text_delta", text: "With tabs." },
    ]);
    expect(turn?.items).toEqual([
      { kind: "text", text: "Writing." },
      { kind: "steer", text: "Use tabs." },
      { kind: "text", text: "With tabs." },
    ]);
  });

  it("shows where the model was told a background job finished", () => {
    const [turn] = buildTurns([
      { type: "turn_started", prompt: "" },
      { type: "job_finished", job: "bg1", command: "npm test", exit_code: 1 },
    ]);
    expect(turn?.prompt).toBe("");
    expect(turn?.items).toEqual([{ kind: "job", job: "bg1", command: "npm test", exitCode: 1 }]);
  });

  it("keeps the files sent with a prompt and the pictures a result carried", () => {
    const [turn] = buildTurns([
      {
        type: "turn_started",
        prompt: "What's in these?",
        images: 1,
        files: [
          { name: "report.pdf", kind: "pdf", size: 1200, path: ".zwans/attachments/report.pdf" },
          { name: "odd", kind: "hologram", size: 3, path: ".zwans/attachments/odd" },
        ],
      },
      { type: "tool_call_requested", call_id: "r1", name: "Read", args: { path: "shot.png" } },
      { type: "tool_result", call_id: "r1", content: "PNG image", images: 2 },
    ]);
    expect(turn?.images).toBe(1);
    expect(turn?.files).toEqual([
      { name: "report.pdf", kind: "pdf", size: 1200, path: ".zwans/attachments/report.pdf" },
      { name: "odd", kind: "other", size: 3, path: ".zwans/attachments/odd" },
    ]);
    const call = turn?.items[0]?.kind === "tool" ? turn.items[0].call : null;
    expect(call?.result?.images).toBe(2);
  });

  it("groups text, calls, results, diffs and questions into turns", () => {
    const events: RawEvent[] = [
      { type: "turn_started", prompt: "Fix the bug." },
      { type: "text_delta", text: "Looking" },
      { type: "text_delta", text: " now." },
      { type: "tool_call_requested", call_id: "c1", name: "Edit", args: { path: "a.py" } },
      { type: "permission_requested", call_id: "c1", reason: "Edit a.py changes files", rules: ["Edit(a.py)"] },
      { type: "permission_resolved", call_id: "c1", allowed: true },
      { type: "tool_result", call_id: "c1", content: "Replaced 1 occurrence in a.py.", diff: "--- a/a.py\n" },
      { type: "usage_updated", input_tokens: 10, output_tokens: 5, cache_read_tokens: 90 },
      { type: "turn_ended", stop_reason: "end_turn" },
      { type: "turn_started", prompt: "Now push." },
      { type: "tool_call_requested", call_id: "c2", name: "Bash", args: { command: "git push" } },
      { type: "permission_requested", call_id: "c2", reason: "`git push` uses the network", rules: [] },
    ];

    const turns = buildTurns(events);

    expect(turns.map((t) => t.prompt)).toEqual(["Fix the bug.", "Now push."]);
    const [first, second] = turns;
    expect(first!.items[0]).toEqual({ kind: "text", text: "Looking now." });
    const edit = first!.items[1];
    expect(edit?.kind === "tool" && edit.call.permission?.state).toBe("allowed");
    expect(edit?.kind === "tool" && edit.call.result?.diff).toBe("--- a/a.py\n");
    expect(first!.stop?.reason).toBe("end_turn");
    expect([first!.modelCalls, first!.inputTokens, first!.outputTokens]).toEqual([1, 100, 5]);
    expect(second!.stop).toBeUndefined();
    expect(waitingCalls(turns).map((c) => c.id)).toEqual(["c2"]);
  });

  it("shows what the reviewer let through, and leaves a question to say its own", () => {
    const call = (id: string, decision: string): RawEvent[] => [
      { type: "tool_call_requested", call_id: id, name: "Bash", args: { command: "npm install" } },
      { type: "permission_reviewed", call_id: id, decision, reason: "Installs the project's packages" },
    ];
    const [turn] = buildTurns([
      { type: "turn_started", prompt: "Run the tests" },
      ...call("c1", "allow"),
      { type: "usage_updated", input_tokens: 900, output_tokens: 20, purpose: "review" },
      ...call("c2", "ask"),
      { type: "permission_requested", call_id: "c2", reason: "It publishes", rules: [] },
    ]);
    const permissions = turn!.items.map((item) => (item.kind === "tool" ? item.call.permission : undefined));
    expect(permissions[0]).toMatchObject({ state: "reviewed", reason: "Installs the project's packages" });
    expect(permissions[1]).toMatchObject({ state: "asking", reason: "It publishes" });
    expect(turn!.modelCalls).toBe(0);
  });

  it("stops waiting on a permission question once its turn has ended", () => {
    const asking: RawEvent[] = [
      { type: "turn_started", prompt: "Push it." },
      { type: "tool_call_requested", call_id: "c1", name: "Bash", args: { command: "git push" } },
      { type: "permission_requested", call_id: "c1", reason: "`git push` uses the network", rules: [] },
    ];
    const stateOf = (events: RawEvent[]) => {
      const item = buildTurns(events)[0]!.items[0];
      return item?.kind === "tool" ? item.call.permission?.state : undefined;
    };
    expect(waitingCalls(buildTurns(asking)).map((c) => c.id)).toEqual(["c1"]);
    // Stopped while it asked: no answer came, and none can be given now.
    const stopped = [...asking, { type: "turn_ended", stop_reason: "interrupted" }];
    expect(waitingCalls(buildTurns(stopped))).toEqual([]);
    expect(stateOf(stopped)).toBe("unanswered");
    // Cut off without even that, as by a crash, and then carried on.
    const carriedOn = [...asking, { type: "turn_started", prompt: "Never mind." }];
    expect(waitingCalls(buildTurns(carriedOn))).toEqual([]);
    expect(stateOf(carriedOn)).toBe("unanswered");
    // An answered one keeps its answer.
    const answered = [...asking, { type: "permission_resolved", call_id: "c1", allowed: false }, stopped.at(-1)!];
    expect(stateOf(answered)).toBe("declined");
  });

  it("keeps a scheduled run's question open after its turn stopped to wait", () => {
    const asking: RawEvent[] = [
      { type: "turn_started", prompt: "Push it." },
      { type: "tool_call_requested", call_id: "c1", name: "Bash", args: { command: "git push" } },
      { type: "permission_requested", call_id: "c1", reason: "`git push` uses the network", rules: [] },
      { type: "turn_ended", stop_reason: "waiting" },
    ];
    expect(waitingCalls(buildTurns(asking), ["c1"]).map((c) => c.id)).toEqual(["c1"]);
    expect(waitingCalls(buildTurns(asking), [])).toEqual([]); // answered somewhere else
    expect(waitingCalls(buildTurns(asking))).toEqual([]); // a transcript, with nobody to ask

    // Answered: the same turn goes on, and shows its call once.
    const [turn, ...others] = buildTurns([
      ...asking,
      { type: "turn_resumed", turn: 1, call_id: "c1", name: "Bash", args: { command: "git push" } },
      { type: "permission_resolved", call_id: "c1", allowed: true },
      { type: "tool_result", call_id: "c1", content: "pushed" },
    ]);
    expect(others).toEqual([]);
    expect(turn!.stop).toBeUndefined();
    expect(turn!.items).toHaveLength(1);

    // Sent something else instead.
    const [left] = buildTurns([...asking, { type: "turn_started", prompt: "Never mind." }]);
    const item = left!.items[0];
    expect(item?.kind === "tool" && item.call.permission?.state).toBe("unanswered");
  });

  it("waits only on the questions the server still holds open", () => {
    const turns = buildTurns([
      { type: "turn_started", prompt: "Push it." },
      { type: "tool_call_requested", call_id: "c1", name: "Bash", args: { command: "git push" } },
      { type: "permission_requested", call_id: "c1", reason: "`git push` uses the network", rules: [] },
    ]);
    expect(waitingCalls(turns, ["c1"]).map((c) => c.id)).toEqual(["c1"]);
    expect(waitingCalls(turns, [])).toEqual([]); // a session reopened after it was cut off
  });

  it("puts a subagent's calls under the Task call that started it", () => {
    const events: RawEvent[] = [
      { type: "turn_started", prompt: "Find it." },
      { type: "tool_call_requested", call_id: "t1", name: "Task", args: { description: "search", prompt: "..." } },
      {
        type: "subagent",
        task: "search",
        event: { type: "tool_call_requested", call_id: "s1", name: "Grep", args: { pattern: "load" } },
      },
      { type: "subagent", task: "search", event: { type: "text_delta", text: "ignored" } },
      { type: "subagent", task: "search", event: { type: "tool_result", call_id: "s1", content: "x.py:3" } },
      { type: "tool_result", call_id: "t1", content: "It's in x.py." },
    ];

    const [turn] = buildTurns(events);
    const task = turn!.items[0];

    expect(turn!.items).toHaveLength(1);
    expect(task?.kind === "tool" && task.call.subcalls.map((c) => [c.name, c.result?.content])).toEqual([
      ["Grep", "x.py:3"],
    ]);
  });
});

describe("permission questions", () => {
  const ask = (rules: string[], preview?: string): ToolCall => {
    const events: RawEvent[] = [
      { type: "turn_started", prompt: "Go." },
      { type: "tool_call_requested", call_id: "w", name: "Write", args: { path: "a.py", content: "x = 1\n" } },
      { type: "permission_requested", call_id: "w", reason: "Write a.py changes files", rules, preview },
    ];
    const item = buildTurns(events)[0]!.items[0];
    if (item?.kind !== "tool") throw new Error("no call");
    return item.call;
  };

  it("offers always only when there are rules for it to add", () => {
    expect(canAlwaysAllow(ask(["Write(a.py)"]))).toBe(true);
    expect(canAlwaysAllow(ask([]))).toBe(false);
  });

  it("shows the diff a Write would make, and whether it makes a new file", () => {
    const created = ask([], "--- /dev/null\n+++ b/a.py\n@@ -0,0 +1 @@\n+x = 1\n");
    expect(diffOf(created)).toContain("+x = 1");
    expect(writeKind(created)).toBe("New file");
    const replaced = ask([], "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-y = 2\n+x = 1\n");
    expect(writeKind(replaced)).toBe("Replaces the existing file");
    expect(diffOf(ask([]))).toBeNull();
  });

  it("shows what a call changed once it has run, not the preview", () => {
    const call = ask([], "--- /dev/null\n+++ b/a.py\n");
    call.permission!.state = "declined";
    call.result = { content: "Declined.", isError: true, untrusted: false, diff: null };
    expect(diffOf(call)).toBeNull();
    expect(writeKind(call)).toBe("");
  });
});

describe("nextSteps", () => {
  const ended = { type: "turn_ended", stop_reason: "end_turn" };
  it("offers what the last turn suggested, until another turn starts", () => {
    const suggested = { type: "suggested", prompts: ["Run the tests", "Commit this"] };
    const usage = { type: "usage_updated", input_tokens: 1, output_tokens: 1, purpose: "review" };
    const aside = { ...usage, purpose: "aside" };
    expect(buildTurns([{ type: "turn_started", prompt: "x" }, aside])[0]!.modelCalls).toBe(0);
    expect(nextSteps([{ type: "turn_started", prompt: "Fix it" }, ended, suggested, usage])).toEqual([
      "Run the tests",
      "Commit this",
    ]);
    expect(nextSteps([ended, suggested, { type: "turn_started", prompt: "Run the tests" }])).toEqual([]);
    expect(nextSteps([{ type: "turn_started", prompt: "Hi" }, ended])).toEqual([]);
  });
});

describe("language servers", () => {
  it("marks a server Zwans started itself, and says what an Lsp call asks", () => {
    const [turn] = buildTurns([
      { type: "turn_started", prompt: "Fix it." },
      { type: "tool_call_requested", call_id: "w1", name: "Write", args: { path: "a.py", content: "x" } },
      { type: "tool_result", call_id: "w1", content: "Created a.py." },
      {
        type: "tool_call_requested",
        call_id: "w1-lsp-pyright",
        name: "LanguageServer",
        args: { command: "pyright-langserver --stdio", language: "Python" },
        by: "zwans",
      },
      { type: "tool_result", call_id: "w1-lsp-pyright", content: "Started pyright for Python files." },
    ]);
    const [write, server] = turn!.items.map((item) => (item.kind === "tool" ? item.call : null));
    expect(write?.byZwans).toBeUndefined();
    expect(server?.byZwans).toBe(true);
    expect(keyArgument(server!)).toBe("pyright-langserver --stdio");
    const lsp = { name: "Lsp", args: { operation: "definition", path: "shop.py", line: 7, symbol: "Store" } };
    expect(keyArgument(lsp)).toBe("definition Store in shop.py:7");
    expect(keyArgument({ name: "Lsp", args: { operation: "symbols", path: "shop.py" } })).toBe("symbols in shop.py");
  });
});
