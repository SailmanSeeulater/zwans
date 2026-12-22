import { describe, expect, it } from "vitest";
import { buildTurns } from "./events";
import { askedAgain, canAskAgain, failureOf, gotSomewhere } from "./retry";

const start = (prompt: string, turn = 1) => ({ type: "turn_started", prompt, turn });
const error = { type: "error", message: "Couldn't reach Ollama." };
const ended = (stop_reason: string) => ({ type: "turn_ended", stop_reason });
const tool = { type: "tool_call_requested", id: "c1", name: "Read", input: {} };

describe("a turn that failed", () => {
  it("says why, and can be asked again", () => {
    const [turn] = buildTurns([start("Fix it"), error, ended("error")]);
    expect(failureOf(turn!)).toBe("Couldn't reach Ollama.");
    expect(canAskAgain(turn!)).toBe(true);
    expect(gotSomewhere(turn!)).toBe(false);
  });

  it("counts when Zwans failed and the turn never said it ended", () => {
    const [turn] = buildTurns([start("Fix it"), error]);
    expect(canAskAgain(turn!)).toBe(true);
  });

  it("has something to carry on with once a tool was used", () => {
    const [turn] = buildTurns([start("Fix it"), tool, error, ended("error")]);
    expect(gotSomewhere(turn!)).toBe(true);
  });

  it("isn't one that was stopped, finished after an error, or belongs to a loop", () => {
    const loop = { type: "loop_ended", reason: "failed", detail: "" };
    for (const events of [
      [start("Fix it"), ended("interrupted")],
      [start("Fix it"), error, ended("end_turn")],
      [start("Fix it"), error, loop, ended("error")],
    ]) {
      expect(canAskAgain(buildTurns(events)[0]!)).toBe(false);
    }
  });

  it("gives way to the same prompt asked again, but not to another", () => {
    const failed = [start("Fix it"), error, ended("error")];
    const [first, second] = buildTurns([...failed, start("Fix it"), ended("end_turn")]);
    expect(askedAgain(first!, second)).toBe(true);
    expect(askedAgain(first!, undefined)).toBe(false);
    const [other, next] = buildTurns([...failed, start("Never mind")]);
    expect(askedAgain(other!, next)).toBe(false);
    const [worked, later] = buildTurns([start("Fix it"), tool, error, ended("error"), start("Fix it", 2)]);
    expect(askedAgain(worked!, later)).toBe(false);
  });
});
