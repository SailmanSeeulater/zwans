import { describe, expect, it } from "vitest";
import type { JobInfo } from "./api";
import type { ToolCall, Turn } from "./events";
import {
  applyOutput,
  EMPTY_OUTPUT,
  isOutputMessage,
  keepTail,
  MAX_ENTRIES,
  MAX_TEXT,
  outputEntries,
  plainOutput,
  readResult,
  runningCount,
  shortDuration,
  type OutputState,
} from "./output";

function bash(id: string, command: string, result?: string, extra: Partial<ToolCall> = {}): ToolCall {
  return {
    id,
    name: "Bash",
    args: { command },
    hooks: [],
    subcalls: [],
    ...(result !== undefined && { result: { content: result, isError: false, untrusted: false, diff: null } }),
    ...extra,
  };
}

function turn(calls: ToolCall[], ended = true): Turn {
  return {
    prompt: "p",
    number: 1,
    images: 0,
    items: calls.map((call) => ({ kind: "tool", call })),
    modelCalls: 0,
    inputTokens: 0,
    outputTokens: 0,
    ...(ended && { stop: { reason: "end_turn", detail: "" } }),
  };
}

function job(id: string, extra: Partial<JobInfo> = {}): JobInfo {
  return {
    id,
    command: `serve ${id}`,
    owner: "session",
    running: true,
    left_running: false,
    stopped: false,
    exit_code: null,
    seconds: 5,
    ...extra,
  };
}

const feed = (messages: Record<string, unknown>[], start: OutputState = EMPTY_OUTPUT) =>
  messages.reduce((state, message, i) => applyOutput(state, message, 1_000 * (i + 1)), start);

describe("applyOutput", () => {
  it("keeps a command's output as it arrives, and how it ended", () => {
    const state = feed([
      { type: "command_output", call_id: "c1", command: "ls", text: "a\n" },
      { type: "command_output", call_id: "c1", command: "ls", text: "b\n" },
      { type: "command_done", call_id: "c1", exit_code: 2, timed_out: false },
    ]);

    expect(state.calls.c1).toEqual({
      command: "ls",
      text: "a\nb\n",
      done: true,
      exitCode: 2,
      timedOut: false,
      startedAt: 1_000,
      endedAt: 3_000,
    });
  });

  it("takes a cancelled command's exit code as unknown", () => {
    const state = feed([
      { type: "command_output", call_id: "c1", command: "sleep 9", text: "" },
      { type: "command_done", call_id: "c1", exit_code: null, timed_out: false },
    ]);
    expect(state.calls.c1?.exitCode).toBeNull();
  });

  it("replaces a job's output when told to, and adds to it otherwise", () => {
    const state = feed([
      { type: "job_output", job: "bg1", text: "old", replace: false },
      { type: "job_output", job: "bg1", text: "since connecting\n", replace: true },
      { type: "job_output", job: "bg1", text: "more\n", replace: false },
    ]);
    expect(state.jobs.bg1).toBe("since connecting\nmore\n");
  });

  it("keeps only the end of a long output", () => {
    const long = `${"x".repeat(MAX_TEXT)}\nlast line`;
    const state = feed([{ type: "command_output", call_id: "c1", command: "yes", text: long }]);
    expect(state.calls.c1!.text.length).toBeLessThanOrEqual(MAX_TEXT);
    expect(state.calls.c1!.text.endsWith("last line")).toBe(true);
  });

  it("leaves the state alone for other messages", () => {
    expect(applyOutput(EMPTY_OUTPUT, { type: "status" }, 1)).toBe(EMPTY_OUTPUT);
    expect(applyOutput(EMPTY_OUTPUT, { type: "command_output", text: "no id" }, 1)).toBe(EMPTY_OUTPUT);
  });

  it("forgets the oldest finished commands' text once there are many", () => {
    let state = EMPTY_OUTPUT;
    for (let i = 0; i < 100; i++) {
      state = applyOutput(state, { type: "command_output", call_id: `c${i}`, command: "x", text: "y" }, i);
      state = applyOutput(state, { type: "command_done", call_id: `c${i}`, exit_code: 0 }, i);
    }
    expect(state.order.length).toBeLessThanOrEqual(60);
    expect(state.calls.c99).toBeDefined();
    expect(state.calls.c0).toBeUndefined();
  });
});

describe("isOutputMessage", () => {
  it("knows the three output messages", () => {
    expect(isOutputMessage({ type: "command_output" })).toBe(true);
    expect(isOutputMessage({ type: "command_done" })).toBe(true);
    expect(isOutputMessage({ type: "job_output" })).toBe(true);
    expect(isOutputMessage({ type: "tool_result" })).toBe(false);
  });
});

describe("keepTail", () => {
  it("starts at a line where it can", () => {
    expect(keepTail("aaa\nbbb\nccc", 6)).toBe("ccc");
    expect(keepTail("short", 10)).toBe("short");
  });
});

describe("readResult", () => {
  it("splits off the exit code, or the timeout", () => {
    expect(readResult("hi\n(exit code 3)")).toEqual({ text: "hi", exitCode: 3, timedOut: false });
    expect(readResult("hi\nStopped after 120s because it hadn't finished.")).toEqual({
      text: "hi",
      exitCode: null,
      timedOut: true,
    });
    expect(readResult("refused")).toEqual({ text: "refused", exitCode: null, timedOut: false });
  });
});

describe("outputEntries", () => {
  it("puts running commands first, then jobs, then finished commands, newest first", () => {
    const turns = [
      turn([bash("c1", "npm test", "ok\n(exit code 0)", { seconds: 2 }), bash("c2", "false", "(exit code 1)")]),
      turn([bash("c3", "npm run build")], false),
    ];
    const state = feed([{ type: "command_output", call_id: "c3", command: "npm run build", text: "building" }]);
    const entries = outputEntries(state, [job("bg1"), job("bg2", { running: false, exit_code: 0 })], turns, 10_000);

    expect(entries.map((e) => [e.key, e.state])).toEqual([
      ["c:c3", "running"],
      ["j:bg1", "running"],
      ["j:bg2", "ok"],
      ["c:c2", "failed"],
      ["c:c1", "ok"],
    ]);
    expect(entries[0]).toMatchObject({ text: "building", startedAt: 1_000 });
    expect(entries[1]).toMatchObject({ startedAt: 5_000, seconds: null });
    expect(entries.at(-1)).toMatchObject({ text: "ok", exitCode: 0, seconds: 2 });
    expect(runningCount(entries)).toBe(2);
  });

  it("prefers the streamed output to the shortened result", () => {
    const turns = [turn([bash("c1", "cat big", "start … end\n(exit code 0)")])];
    const state = feed([
      { type: "command_output", call_id: "c1", command: "cat big", text: "the whole thing" },
      { type: "command_done", call_id: "c1", exit_code: 0, timed_out: false },
    ]);
    expect(outputEntries(state, [], turns, 0)[0]).toMatchObject({ text: "the whole thing", state: "ok" });
  });

  it("shows a running command that hasn't printed anything yet", () => {
    const turns = [turn([bash("c1", "sleep 30")], false)];
    expect(outputEntries(EMPTY_OUTPUT, [], turns, 0)[0]).toMatchObject({ state: "running", text: "" });
  });

  it("leaves out commands that never ran, and background starts, which the jobs cover", () => {
    const asking = bash("c1", "rm -rf build", undefined, {
      permission: { state: "asking", reason: "", rules: [], preview: null },
    });
    const cutOff = bash("c2", "make");
    const started = bash("c3", "npm run dev", "Started in the background as bg1.");
    started.args.run_in_background = true;
    expect(outputEntries(EMPTY_OUTPUT, [], [turn([cutOff]), turn([asking, started], false)], 0)).toEqual([]);
  });

  it("includes a subagent's commands", () => {
    const task: ToolCall = { id: "t1", name: "Task", args: {}, hooks: [], subcalls: [bash("s1", "ls", "(exit code 0)")] };
    expect(outputEntries(EMPTY_OUTPUT, [], [turn([task])], 0).map((e) => e.id)).toEqual(["s1"]);
  });

  it("marks a stopped job, a timed out command and a cancelled one", () => {
    const turns = [turn([bash("c1", "slow", "…\nStopped after 5s because it hadn't finished."), bash("c2", "cancelled")])];
    const state = feed([{ type: "command_done", call_id: "c2", exit_code: null, timed_out: false }]);
    const entries = outputEntries(state, [job("bg1", { running: false, stopped: true, exit_code: -15 })], turns, 0);
    expect(entries.map((e) => [e.id, e.state])).toEqual([
      ["bg1", "stopped"],
      ["c2", "stopped"],
      ["c1", "failed"],
    ]);
    expect(entries[2]?.timedOut).toBe(true);
  });

  it("shows at most MAX_ENTRIES", () => {
    const calls = Array.from({ length: 50 }, (_, i) => bash(`c${i}`, `echo ${i}`, "(exit code 0)"));
    const entries = outputEntries(EMPTY_OUTPUT, [], [turn(calls)], 0);
    expect(entries).toHaveLength(MAX_ENTRIES);
    expect(entries[0]?.id).toBe("c49");
  });

  it("ends a command at its result even when its command_done never came", () => {
    // The connection dropped between its last output and its end.
    const turns = [turn([bash("c1", "npm test", "ok\n(exit code 0)")])];
    const state = feed([{ type: "command_output", call_id: "c1", command: "npm test", text: "ok" }]);
    expect(outputEntries(state, [], turns, 0)[0]).toMatchObject({ state: "ok", exitCode: 0, text: "ok" });
  });

  it("keeps a job running while what its shell left behind runs, so it can be stopped", () => {
    const left = job("bg1", { running: false, left_running: true, exit_code: 0 });
    expect(outputEntries(EMPTY_OUTPUT, [left], [], 0)[0]?.state).toBe("running");
  });

  it("gives a job the output that arrived for it", () => {
    const state = feed([{ type: "job_output", job: "bg1", text: "ready on :3000", replace: true }]);
    expect(outputEntries(state, [job("bg1")], [], 0)[0]?.text).toBe("ready on :3000");
  });
});

describe("plainOutput", () => {
  it("drops colour codes and keeps what a rewritten line ended as", () => {
    expect(plainOutput("\x1b[32mpassed\x1b[0m")).toBe("passed");
    expect(plainOutput("10%\r50%\r100%\ndone\r\n")).toBe("100%\ndone\n");
    expect(plainOutput("\x1b]0;title\x07text")).toBe("text");
  });
});

describe("shortDuration", () => {
  it("is short", () => {
    expect(shortDuration(1.24)).toBe("1.2s");
    expect(shortDuration(42)).toBe("42s");
    expect(shortDuration(72)).toBe("1m 12s");
    expect(shortDuration(7_500)).toBe("2h 5m");
  });
});
