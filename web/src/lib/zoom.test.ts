import { describe, expect, it } from "vitest";
import { ZOOM_SCRIPT, barOnScreen, zoomOf } from "./zoom";

describe("zoomOf", () => {
  it("is what the app says", () => {
    expect(zoomOf(0.8333, 756, 907)).toBe(0.8333);
  });
  it("is worked out from the window's widths without the app's word", () => {
    expect(zoomOf(undefined, 756, 907)).toBe(0.83);
    expect(zoomOf(undefined, 756, 378)).toBe(2);
    expect(zoomOf(undefined, 756, 756)).toBe(1);
  });
  it("is 1 when there's nothing sensible to go on", () => {
    expect(zoomOf(undefined, 0, 0)).toBe(1);
    expect(zoomOf(undefined, 756, 12)).toBe(1);
    expect(zoomOf(Number.NaN, 756, 756)).toBe(1);
    expect(zoomOf(40, 756, 756)).toBe(1);
  });
});

describe("barOnScreen", () => {
  it("stays 60px on screen until the page is zoomed in past it", () => {
    expect(barOnScreen(0.5)).toBe(60);
    expect(barOnScreen(1)).toBe(60);
    expect(barOnScreen(1.5)).toBe(78);
  });
});

describe("ZOOM_SCRIPT", () => {
  function run(desktop: boolean, bridge: { zoom?: () => number; setBarHeight?: (px: number) => void } | undefined) {
    const vars: Record<string, string> = {};
    const listeners: Record<string, () => void> = {};
    const window = {
      zwansDesktop: bridge,
      outerWidth: 756,
      innerWidth: 907,
      addEventListener: (name: string, fn: () => void) => (listeners[name] = fn),
    };
    const document = {
      documentElement: {
        dataset: desktop ? { desktop: "1" } : {},
        style: { setProperty: (name: string, value: string) => (vars[name] = value) },
      },
    };
    new Function("window", "document", ZOOM_SCRIPT)(window, document);
    return { vars, listeners, window };
  }

  it("does nothing in a browser", () => {
    expect(run(false, undefined).vars).toEqual({});
  });

  it("sets the zoom and tells the app how tall the strip is", () => {
    const heights: number[] = [];
    let zoom = 0.8333;
    const { vars, listeners } = run(true, { zoom: () => zoom, setBarHeight: (px) => heights.push(px) });
    expect(vars).toEqual({ "--zoom": "0.8333" });
    expect(heights).toEqual([60]);
    listeners.resize?.(); // the window's size changed, not the zoom
    expect(heights).toEqual([60]);
    zoom = 1.728;
    listeners.resize?.();
    expect(vars).toEqual({ "--zoom": "1.728" });
    expect(heights).toEqual([60, 52 * 1.728]);
  });

  it("works from the window's widths with an app that doesn't say", () => {
    const { vars, listeners, window } = run(true, {});
    expect(vars).toEqual({ "--zoom": "0.83" });
    window.innerWidth = 756;
    listeners.resize?.();
    expect(vars).toEqual({ "--zoom": "1" });
  });
});
