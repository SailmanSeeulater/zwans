import { describe, expect, it } from "vitest";
import { bySet, costScale, grouped, nearest, passRange, placeLabels, rateTicks, spaced } from "./leaderboard";

describe("costScale", () => {
  it("is linear from zero when the costs are close", () => {
    const scale = costScale([0.02, 0.04]);
    expect(scale.log).toBe(false);
    expect(scale.at(0)).toBe(0);
    expect(scale.at(0.04)).toBeCloseTo(1 / 1.1);
    expect(scale.ticks[0]).toBe(0);
  });

  it("is a log axis when they are far apart", () => {
    const scale = costScale([0.01, 0.1, 1]);
    expect(scale.log).toBe(true);
    // Equal ratios are equal distances.
    expect(scale.at(0.1) - scale.at(0.01)).toBeCloseTo(scale.at(1) - scale.at(0.1));
    expect(scale.at(0.01)).toBeGreaterThan(0);
    expect(scale.at(1)).toBeLessThan(1);
    expect(scale.ticks).toEqual([0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1].map((t) => expect.closeTo(t)));
  });

  it("stays linear when a row is free, and handles one row or none", () => {
    expect(costScale([0, 0.01, 5]).log).toBe(false);
    expect(costScale([3]).log).toBe(false);
    expect(costScale([0]).at(0)).toBe(0);
    expect(costScale([]).ticks).toHaveLength(5);
  });
});

describe("rateTicks", () => {
  const close = (ticks: number[]) => ticks.map((t) => expect.closeTo(t));

  it("starts as high as the rows allow, at a round number", () => {
    expect(rateTicks([1, 0.93])).toEqual(close([0.9, 0.92, 0.94, 0.96, 0.98, 1]));
    expect(rateTicks([1, 0.86])).toEqual(close([0.8, 0.85, 0.9, 0.95, 1]));
    expect(rateTicks([1, 0.6])).toEqual(close([0.5, 0.6, 0.7, 0.8, 0.9, 1]));
    expect(rateTicks([1, 0.24])).toEqual([0, 0.25, 0.5, 0.75, 1]);
    expect(rateTicks([])).toHaveLength(6);
  });
});

describe("passRange", () => {
  it("gives what the server gives", () => {
    // From tests/test_server.py: 3 of 3 starts at 0.438.
    expect(passRange(3, 3)[0]).toBeCloseTo(0.438, 2);
    expect(passRange(3, 3)[1]).toBe(1);
    const [low, high] = passRange(4, 17);
    expect(low).toBeCloseTo(0.096, 2);
    expect(high).toBeCloseTo(0.473, 2);
  });

  it("says nothing about a run with no attempts", () => {
    expect(passRange(0, 0)).toEqual([0, 1]);
  });
});

describe("placeLabels", () => {
  const frame = { width: 1000, height: 300 };
  const overlaps = (points: { x: number; y: number }[], texts: string[]) => {
    const labels = placeLabels(points, texts, frame);
    const w = (i: number) => texts[i]!.length * 7.5;
    const bad: string[] = [];
    labels.forEach((label, i) => {
      points.forEach((p, j) => {
        if (Math.abs(p.x - label.x) < w(i) / 2 + 5 && Math.abs(p.y - label.y) < 6 + 5) bad.push(`${texts[i]} on dot ${j}`);
      });
      labels.forEach((other, j) => {
        if (j > i && Math.abs(other.x - label.x) < (w(i) + w(j)) / 2 && Math.abs(other.y - label.y) < 12) bad.push(`${texts[i]} on ${texts[j]}`);
      });
    });
    return bad;
  };

  it("puts a lone dot's label right beside it", () => {
    const [label] = placeLabels([{ x: 100, y: 100 }], ["1"], frame);
    expect(label).toEqual({ x: 115, y: 100, led: false });
  });

  it("keeps labels off dots and each other where dots crowd", () => {
    // Rows 4, 8, 9 and 11 of the hard tasks' board, which printed over one another.
    const points = [
      { x: 178, y: 58 },
      { x: 182, y: 63 },
      { x: 172, y: 70 },
      { x: 160, y: 90 },
    ];
    expect(overlaps(points, ["4", "8", "9", "11"])).toEqual([]);
    expect(overlaps(points.map((p) => ({ x: p.x + 800, y: p.y - 50 })), ["4", "8", "9", "11"])).toEqual([]);
  });
});

describe("nearest", () => {
  it("finds the closest dot within reach", () => {
    const points = [
      { x: 0, y: 0 },
      { x: 10, y: 0 },
    ];
    expect(nearest(points, { x: 7, y: 0 })).toBe(1);
    expect(nearest(points, { x: 50, y: 0 }, 20)).toBe(-1);
    expect(nearest([], { x: 0, y: 0 })).toBe(-1);
  });
});

describe("bySet", () => {
  it("puts runs of the same tasks together, whatever order they list them in", () => {
    const sets = bySet([{ tasks: ["a", "b"] }, { tasks: ["a", "c"] }, { tasks: ["b", "a"] }]);
    expect(sets.map((set) => set.runs.length)).toEqual([2, 1]);
  });
});

describe("spaced", () => {
  it("drops the marks there's no room for", () => {
    expect(spaced([0, 1, 2, 3, 4], (t) => t * 30, 50)).toEqual([0, 2, 4]);
    expect(spaced([], (t) => t, 50)).toEqual([]);
  });
});

describe("grouped", () => {
  it("leaves a wider gap between tasks", () => {
    expect(grouped([{ task: "a" }, { task: "a" }, { task: "b" }], 0.5)).toEqual([0, 1, 2.5]);
    expect(grouped([])).toEqual([]);
  });
});
