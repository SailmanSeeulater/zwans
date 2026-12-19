import { describe, expect, it } from "vitest";
import { applyAside, isAsideMessage, newAside } from "./aside";

describe("a side question", () => {
  const asked = newAside("  why that file?  ", "a1");

  it("starts with no answer", () => {
    expect(asked).toEqual({ id: "a1", question: "why that file?", answer: "", done: false });
  });

  it("gets an id of its own when none is given", () => {
    const [one, two] = [newAside("a"), newAside("a")];
    expect(one.id).not.toBe(two.id);
    expect(one.id.length).toBeGreaterThan(8);
  });

  it("gathers its answer as it comes, then finishes", () => {
    let aside = applyAside(asked, { type: "aside_delta", id: "a1", text: "It holds " });
    aside = applyAside(aside, { type: "aside_delta", id: "a1", text: "the parser." });
    expect(aside).toMatchObject({ answer: "It holds the parser.", done: false });
    aside = applyAside(aside, { type: "aside_done", id: "a1" });
    expect(aside).toMatchObject({ answer: "It holds the parser.", done: true, error: undefined });
    // Nothing is added once it's done.
    expect(applyAside(aside, { type: "aside_delta", id: "a1", text: "more" })).toBe(aside);
  });

  it("keeps what it had when it fails part-way", () => {
    const part = applyAside(asked, { type: "aside_delta", id: "a1", text: "It" });
    const failed = applyAside(part, { type: "aside_done", id: "a1", error: "The model is unreachable." });
    expect(failed).toMatchObject({ answer: "It", done: true, error: "The model is unreachable." });
  });

  it("ignores another question's messages", () => {
    expect(applyAside(asked, { type: "aside_delta", id: "old", text: "stale" })).toBe(asked);
    expect(applyAside(asked, { type: "aside_done", id: "old" })).toBe(asked);
    expect(applyAside(null, { type: "aside_delta", id: "a1", text: "x" })).toBeNull();
  });

  it("tells its messages from the session's events", () => {
    expect(isAsideMessage({ type: "aside_delta" })).toBe(true);
    expect(isAsideMessage({ type: "aside_done" })).toBe(true);
    expect(isAsideMessage({ type: "text_delta" })).toBe(false);
  });
});
