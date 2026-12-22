import { describe, expect, it } from "vitest";
import type { ToolCall } from "./events";
import { sourceLink, sourceName, studyStep } from "./study";

const call = (args: Record<string, unknown>, isError = false): ToolCall => ({
  id: "s", name: "Study", args, hooks: [], subcalls: [],
  result: { content: "", isError, untrusted: true, diff: null },
});

describe("studyStep", () => {
  it("says each step in a line", () => {
    expect(studyStep(call({ action: "start", topic: "CRDTs", questions: ["How?", 3] }))).toMatchObject({ label: "Learning", line: "CRDTs", questions: ["How?"] });
    expect(studyStep(call({ action: "note", question: 1, finding: "By id.", source: "https://a.org/x" }))).toMatchObject({ label: "Learned", line: "By id.", source: "https://a.org/x" });
    const done = studyStep(call({ action: "finish", summary: "It orders edits.\nMore.", unsure: "Cost." }));
    expect(done?.line).toBe("It orders edits.");
    expect(done?.text).toContain("**Still unsure**");
  });
  it("leaves keeping a guide, a refusal and other tools to the ordinary card", () => {
    expect(studyStep(call({ action: "keep" }))).toBeNull();
    expect(studyStep(call({ action: "note" }, true))).toBeNull();
    expect(studyStep({ ...call({ action: "start" }), name: "Read" })).toBeNull();
  });
  it("shows being sent back as more to do, not as a failure", () => {
    const back = call({ action: "finish" }, true);
    back.result!.content = "Not yet. Still to do:\n- Something tried\n- Three sources\nIf something can't be found, say so.";
    expect(studyStep(back)).toMatchObject({ label: "Not yet", line: "Something tried", text: "- Something tried\n- Three sources" });
  });
});

it("names a source by whose it is, and links only the web", () => {
  expect(sourceName("https://www.example.org/a/b")).toBe("example.org");
  expect(sourceName("https://github.com/acme/merge/blob/HEAD/x.py")).toBe("acme/merge");
  expect(sourceName("notes/a.md")).toBe("a.md");
  expect(sourceLink("https://a.org/x")).toBe("https://a.org/x");
  for (const bad of ["javascript:alert(1)", "file:///etc/passwd", "a.md", "https://a b"]) expect(sourceLink(bad)).toBeNull();
});
