import { describe, expect, it } from "vitest";
import { advance, heal } from "./smooth";

describe("advance", () => {
  it("shows a few characters a frame when nearly caught up", () => {
    const next = advance(100, 110, 1 / 60, true);
    expect(next).toBeGreaterThan(100);
    expect(next).toBeLessThan(110);
  });

  it("goes faster the further behind it is, and catches up within a fraction of a second", () => {
    const small = advance(0, 20, 1 / 60, true);
    const big = advance(0, 600, 1 / 60, true);
    expect(big).toBeGreaterThan(small * 5);
    let shown = 0;
    for (let frame = 0; frame < 30; frame++) shown = advance(shown, 600, 1 / 60, true);
    expect(shown).toBe(600);
  });

  it("turns bursts into an even stream", () => {
    // 40 characters arrive every 150 ms, a model's bursts; the screen draws at 60 a second.
    const frame = 1000 / 60;
    let arrived = 0;
    let shown = 0;
    const steps: number[] = [];
    for (let t = 0; t < 3500; t += frame) {
      arrived = Math.min(800, 40 * (1 + Math.floor(t / 150)));
      const next = advance(shown, arrived, frame / 1000, true);
      steps.push(next - shown);
      shown = next;
    }
    const moving = steps.slice(10, 150); // while it streams
    expect(Math.max(...moving)).toBeLessThanOrEqual(10); // never a burst's 40 at once
    expect(moving.filter((n) => n === 0).length).toBeLessThan(moving.length / 4); // rarely stalls
    expect(shown).toBe(800);
  });

  it("finishes faster once the reply has all arrived", () => {
    expect(advance(0, 300, 1 / 60, false)).toBeGreaterThan(advance(0, 300, 1 / 60, true));
  });

  it("never passes the end or splits an emoji", () => {
    expect(advance(5, 6, 1, true)).toBe(6);
    expect(advance(9, 9, 1, true)).toBe(9);
    const text = "a😀b";
    expect(advance(0, text.length, 1 / 1000, true, text)).toBe(1);
    expect(advance(1, text.length, 1 / 1000, true, text)).toBe(3);
  });
});

describe("heal", () => {
  it("closes bold and code that haven't been closed yet", () => {
    expect(heal("This is **very imp")).toBe("This is **very imp**");
    expect(heal("Run `npm te")).toBe("Run `npm te`");
    expect(heal("Both `a` and **b")).toBe("Both `a` and **b**");
  });

  it("drops a marker with nothing after it, which would flash as a rule or a stray mark", () => {
    expect(heal("Done.\n\n**")).toBe("Done.\n\n");
    expect(heal("Use `")).toBe("Use ");
  });

  it("leaves finished text, earlier paragraphs and code blocks alone", () => {
    expect(heal("All **done** and `ok`.")).toBe("All **done** and `ok`.");
    expect(heal("**a\n\nb")).toBe("**a\n\nb");
    expect(heal("```py\nx = '**'\n")).toBe("```py\nx = '**'\n");
    expect(heal("Stars in code: `**`")).toBe("Stars in code: `**`");
  });
});
