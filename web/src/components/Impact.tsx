"use client";

import Link from "next/link";
import { createContext, useContext, useEffect, useState, type CSSProperties, type ReactNode } from "react";

/** Whether what's inside just arrived while the person watched, rather than being there when
 * the page loaded: only then does it make an entrance (Working.tsx's Enter says so). */
export const Arrived = createContext(false);

/** A number whose digits roll to their new places when it changes. Read out as plain text. */
export function Rolling({ value }: { value: string }) {
  const marks = [...value];
  return (
    <span className="roll">
      <span className="sr-only">{value}</span>
      {marks.map((mark, i) => (
        // Keyed from the right, so the ones stay the ones when the number gains a digit.
        <span key={marks.length - i} className="roll-place" aria-hidden="true">
          <span className="roll-ghost" data-mark={mark} />
          {/\d/.test(mark) ? (
            <span className="roll-digits" style={{ "--digit": mark } as CSSProperties}>
              {"0123456789".split("").map((digit) => (
                <span key={digit} data-digit={digit} />
              ))}
            </span>
          ) : (
            <span className="roll-mark" data-mark={mark} />
          )}
        </span>
      ))}
    </span>
  );
}

const RAYS = 9;

/** A few strokes thrown outward, once, when something is truly finished: a to-do list, a
 * goal, a loop that passed. Nothing when it was finished before the page loaded. */
export function Burst({ when = true }: { when?: boolean }) {
  const arrived = useContext(Arrived);
  const [was] = useState(when && !arrived); // already so when first shown
  if (!when || was) return null;
  return (
    <span className="burst" aria-hidden="true">
      {Array.from({ length: RAYS }, (_, i) => (
        <span key={i} style={{ "--turn": `${(360 / RAYS) * i + (i % 2) * 9}deg`, "--far": `${15 + (i % 3) * 4}px` } as CSSProperties} />
      ))}
    </span>
  );
}

/** A link that needs something first. Pressed too soon it says what, and shakes its head,
 * rather than doing nothing. */
export function ReadyLink({ href, need, className = "", title, children }: { href: string | null; need: string; className?: string; title?: string; children: ReactNode }) {
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!asked) return;
    const timer = setTimeout(() => setAsked(0), 1800);
    return () => clearTimeout(timer);
  }, [asked]);
  if (href) {
    return (
      <Link className={`button button-primary ${className}`} href={href} title={title}>
        {children}
      </Link>
    );
  }
  return (
    <button type="button" className={`button not-ready ${className}`} data-asked={asked ? asked % 2 : undefined} title={need} onClick={() => setAsked((n) => n + 1)}>
      {asked ? <span role="status">{need}</span> : children}
    </button>
  );
}
