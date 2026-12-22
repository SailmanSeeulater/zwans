/** How the evals charts are scaled and labelled, and the range a pass rate comes with. */

export interface Scale {
  /** Where a cost sits along the axis, from 0 (left) to 1 (right). */
  at: (cost: number) => number;
  ticks: number[];
  log: boolean;
}

const FAR_APART = 20; // dearest over cheapest, beyond which a linear axis squashes the cheap ones

/** A linear axis from zero, or a log axis when the costs are far apart, so the cheap rows
 * don't pile up at the left edge. A log axis can't show a cost of zero, so a free row (a
 * local model) keeps the axis linear. */
export function costScale(costs: number[]): Scale {
  const max = Math.max(0, ...costs);
  const min = Math.min(...costs);
  if (costs.length > 1 && min > 0 && max / min > FAR_APART) {
    const low = Math.log10(min / 1.5);
    const high = Math.log10(max * 1.5);
    const ticks: number[] = [];
    for (let power = Math.floor(low); power <= Math.ceil(high); power += 1) {
      for (const step of [1, 2, 5]) {
        const tick = step * 10 ** power;
        if (Math.log10(tick) >= low && Math.log10(tick) <= high) ticks.push(tick);
      }
    }
    return { at: (cost) => (Math.log10(cost) - low) / (high - low), ticks, log: true };
  }
  const top = max > 0 ? max * 1.1 : 1;
  return { at: (cost) => cost / top, ticks: [0, 0.25, 0.5, 0.75, 1].map((f) => f * top), log: false };
}

/** The pass rates the chart's other axis marks, lowest first, ending at 100%. It starts as
 * high as the rates allow, so rows that all pass most of the time aren't squeezed against the
 * top, and it only starts at round numbers. Give it the low end of each range, not the rates
 * themselves, or a wide range gets cut off at the foot of the chart and looks narrow. */
export function rateTicks(rates: number[]): number[] {
  const lowest = Math.min(1, ...rates);
  const [floor, steps] = lowest >= 0.92 ? [0.9, 5] : lowest >= 0.85 ? [0.8, 4] : lowest >= 0.55 ? [0.5, 5] : [0, 4];
  return Array.from({ length: steps + 1 }, (_, i) => floor + (i * (1 - floor)) / steps);
}

/** The marks an axis has room for: each at least `room` past the last one kept. */
export function spaced(ticks: number[], at: (tick: number) => number, room: number): number[] {
  const kept: number[] = [];
  for (const tick of ticks) if (!kept.length || at(tick) - at(kept.at(-1)!) >= room) kept.push(tick);
  return kept;
}

const Z = 1.959964; // 95%

/** The 95% range for a pass rate seen in this many attempts: the Wilson interval, as the
 * server works it out for the leaderboard (eval/compare.py), for the lists it sends without. */
export function passRange(passed: number, attempts: number): [number, number] {
  if (attempts === 0) return [0, 1];
  const rate = passed / attempts;
  const scale = 1 + (Z * Z) / attempts;
  const middle = (rate + (Z * Z) / (2 * attempts)) / scale;
  const half = (Z * Math.sqrt((rate * (1 - rate)) / attempts + (Z * Z) / (4 * attempts * attempts))) / scale;
  return [Math.max(0, middle - half), Math.min(1, middle + half)];
}

export interface Spot {
  x: number;
  y: number;
}

export interface Label extends Spot {
  /** Pushed far enough from its dot that it needs a line back to it. */
  led: boolean;
}

/** The dot nearest the pointer, or -1 when none is within `reach`. */
export function nearest(points: Spot[], at: Spot, reach = Infinity): number {
  let best = -1;
  let closest = reach;
  points.forEach((point, i) => {
    const away = Math.hypot(point.x - at.x, point.y - at.y);
    if (away < closest) [best, closest] = [i, away];
  });
  return best;
}

const LETTER = 7.5; // about how wide a digit is at the chart's label size
const LINE = 13;
const CLOSE = 15; // from a dot's centre to its label's, when there's room beside it
const DIRECTIONS = [0, 180, 270, 90, 315, 225, 45, 135]; // right, left, above, below, corners

/** How far a spot is from the line between two others. */
function fromLine(spot: Spot, a: Spot, b: Spot): number {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const along = Math.max(0, Math.min(1, ((spot.x - a.x) * dx + (spot.y - a.y) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(spot.x - a.x - along * dx, spot.y - a.y - along * dy);
}

/**
 * Where each dot's label goes, centred on the spot it's given, so that no label covers a dot
 * or another label. Each tries the eight places around its dot, then the same eight further
 * out; one that had to go far gets a line back to its dot. `bands` are the ranges drawn as
 * upright lines, which a label avoids when it can.
 */
export function placeLabels(points: Spot[], texts: string[], frame: { width: number; height: number }, bands: { x: number; y1: number; y2: number }[] = [], dot = 7): Label[] {
  const placed: { x: number; y: number; w: number; from: Spot | null }[] = [];
  const crowd = (p: Spot) => points.filter((q) => Math.hypot(p.x - q.x, p.y - q.y) < 40).length;
  // The dots with the least room around them choose last: they need the far places anyway,
  // and the others still get the place right beside them.
  const order = points.map((_, i) => i).sort((i, j) => crowd(points[i]!) - crowd(points[j]!) || i - j);
  const labels: Label[] = points.map((p) => ({ ...p, led: false }));
  for (const i of order) {
    const point = points[i]!;
    const w = (texts[i]?.length ?? 1) * LETTER;
    let best = Infinity;
    for (const [ring, far] of [CLOSE, 24, 33, 43].entries()) {
      DIRECTIONS.forEach((turn, side) => {
        const x = point.x + Math.cos((turn * Math.PI) / 180) * (far + w / 2 - LETTER / 2);
        const y = point.y + Math.sin((turn * Math.PI) / 180) * far;
        let cost = ring * 10 + side;
        if (x - w / 2 < 0 || x + w / 2 > frame.width || y - LINE / 2 < 0 || y + LINE / 2 > frame.height) cost += 1000;
        for (const q of points) if (Math.abs(q.x - x) < w / 2 + dot && Math.abs(q.y - y) < LINE / 2 + dot) cost += 200;
        for (const other of placed) if (Math.abs(other.x - x) < (other.w + w) / 2 + 2 && Math.abs(other.y - y) < LINE) cost += 200;
        // A line back to a dot mustn't run through another label, or that label seems to be its own.
        for (const other of placed) {
          if (ring > 0 && fromLine(other, point, { x, y }) < LINE) cost += 60;
          if (other.from && fromLine({ x, y }, other.from, other) < LINE) cost += 60;
        }
        // A range it crosses can still be read through, so that only counts against a place.
        for (const band of bands) if (Math.abs(band.x - x) < w / 2 + 3 && y + LINE / 2 > band.y1 && y - LINE / 2 < band.y2) cost += 14;
        if (cost < best) {
          best = cost;
          labels[i] = { x, y, led: ring > 0 };
        }
      });
    }
    placed.push({ x: labels[i]!.x, y: labels[i]!.y, w, from: labels[i]!.led ? point : null });
  }
  return labels;
}

/** Items that ran the same tasks, together, in the order each set first ran. */
export function bySet<T extends { tasks: string[] }>(runs: T[]): { key: string; runs: T[] }[] {
  const sets = new Map<string, T[]>();
  for (const run of runs) {
    const key = [...run.tasks].sort().join("|");
    sets.set(key, [...(sets.get(key) ?? []), run]);
  }
  return [...sets].map(([key, list]) => ({ key, runs: list }));
}

/** Where each attempt stands in a row of them, in strokes from the left: a task's attempts
 * side by side, with a wider gap before the next task's. */
export function grouped(attempts: { task: string }[], gap = 0.8): number[] {
  const places: number[] = [];
  attempts.forEach((attempt, i) => {
    const last = places.at(-1);
    places.push(last === undefined ? 0 : last + 1 + (attempts[i - 1]!.task === attempt.task ? 0 : gap));
  });
  return places;
}
