"use client";

/** Small moving parts the side pane and the inspector share. */
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { justNow } from "@/lib/calls";
import { pressed, TICKS, wasTall } from "@/lib/press";

/** Whether motion is off, by Settings or by the system. CSS asks this for itself (globals.css);
 * this is for what a script moves or waits for. */
export function lessMotion(): boolean {
  const { motion } = document.documentElement.dataset;
  return motion === "reduced" || (motion !== "full" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/** Whether something that ended at `endedAt` did so as this appeared, rather than in a session
 * opened later. Decided once, so give what asks a key of its own. */
export function useJustNow(endedAt: number): boolean {
  const [fresh] = useState(() => justNow(endedAt, Date.now()));
  return fresh;
}

/** The time now, ticking once a second while `ticking`, for clocks on what's running. */
export function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 1_000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [ticking]);
  return now;
}

/**
 * What opens under a line: it grows to its own height and shrinks the same way. Its contents
 * are made the first time it opens (a diff is dear to lay out) and kept after that, so
 * closing it has something to close; closed, they're out of reach of Tab and screen readers.
 */
export function Unfold({ open, children }: { open: boolean; children: ReactNode }) {
  const [made, setMade] = useState(open);
  if (open && !made) setMade(true);
  return (
    <div className="unfold" data-open={open || undefined} inert={!open}>
      <div className="unfold-in">{made && children}</div>
    </div>
  );
}

/**
 * The context as it was, as ticks, with those that were kept still standing: the same drawing
 * as the divider in the conversation (Press.tsx), to the same scale. `fall` presses the rest
 * flat as it appears.
 */
export function Ticks({ before, after, fall = false }: { before: number; after: number; fall?: boolean }) {
  const { kept } = pressed(before, after);
  return (
    <span className="ticks" data-fall={fall || undefined} style={{ "--gone": TICKS - kept } as CSSProperties} aria-hidden="true">
      {Array.from({ length: TICKS }, (_, i) => (
        <span
          key={i}
          data-gone={i >= kept || undefined}
          style={{ "--from-end": TICKS - 1 - i, "--tall": wasTall(i).toFixed(2) } as CSSProperties}
        />
      ))}
    </span>
  );
}

/** How far the context is towards being compacted, drawn with the same ticks: those standing
 * are full, and the ones still to come lie flat. */
export function FillingTicks({ share }: { share: number }) {
  const full = share > 0 ? Math.max(1, Math.round(Math.min(share, 1) * TICKS)) : 0;
  return (
    <span className="ticks ticks-filling" aria-hidden="true">
      {Array.from({ length: TICKS }, (_, i) => (
        <span
          key={i}
          data-gone={i >= full || undefined}
          data-last={(i === full - 1 && full < TICKS) || undefined}
          style={{ "--tall": wasTall(i).toFixed(2), "--at": i } as CSSProperties}
        />
      ))}
    </span>
  );
}
