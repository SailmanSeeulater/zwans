import { describe, expect, it } from "vitest";
import { pressed, wasTall } from "./press";

describe("pressed", () => {
  it("keeps the ticks for the share that was kept", () => {
    expect(pressed(100_000, 25_000, 72)).toEqual({ kept: 18, lighter: 75 });
    expect(pressed(194_000, 12_000, 72)).toEqual({ kept: 4, lighter: 94 });
  });
  it("always shows something kept and something gone", () => {
    expect(pressed(200_000, 10, 72).kept).toBe(1);
    expect(pressed(1_000, 999, 72).kept).toBe(71);
  });
  it("takes no change, a gain, or no count as nothing pressed", () => {
    expect(pressed(500, 500, 72)).toEqual({ kept: 72, lighter: 0 });
    expect(pressed(500, 900, 72)).toEqual({ kept: 72, lighter: 0 });
    expect(pressed(0, 0, 72)).toEqual({ kept: 72, lighter: 0 });
  });
  it("gives every tick a steady height", () => {
    for (let i = 0; i < 72; i += 1) {
      expect(wasTall(i)).toBeGreaterThanOrEqual(0.35);
      expect(wasTall(i)).toBeLessThanOrEqual(1);
      expect(wasTall(i)).toBe(wasTall(i));
    }
  });
});
