"use client";

import { useEffect, useRef, useState } from "react";
import { advance } from "@/lib/smooth";

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/**
 * How much of `text` to show now: what was there when it first rendered at once, and what
 * arrives after at an even pace (lib/smooth.ts), one step each frame. `live` is false once
 * the reply has all arrived, and what's left is shown quickly.
 */
export function useSmoothText(text: string, live: boolean): number {
  const [shown, setShown] = useState(text.length);
  const latest = useRef(text.length); // the same, for the frames to carry on from

  useEffect(() => {
    let current = Math.min(latest.current, text.length);
    if (current === text.length) return;
    let frame = 0;
    let last = performance.now();
    const step = (now: number) => {
      const seconds = Math.min(0.1, Math.max(0, now - last) / 1000);
      last = now;
      current = reducedMotion() ? text.length : advance(current, text.length, seconds, live, text);
      latest.current = current;
      setShown(current);
      if (current < text.length) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [text, live]);

  return Math.min(shown, text.length);
}
