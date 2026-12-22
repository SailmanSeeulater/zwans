"use client";

import { ChevronDown } from "lucide-react";
import { useContext, type CSSProperties } from "react";
import { pressed, TICKS, wasTall } from "@/lib/press";
import { Arrived } from "./Impact";
import { Markdown } from "./Markdown";

/**
 * Where the context was compacted: a line across the conversation. Its ticks are the context
 * as it was, and those still standing are the share that was kept, to scale. When it happens
 * while you watch, the rest are pressed flat from the far end in. Opens to the summary that
 * took the older messages' place.
 */
export function Press({ before, after, summary }: { before: number; after: number; summary: string }) {
  const arrived = useContext(Arrived);
  const { kept, lighter } = pressed(before, after);
  return (
    <details className="press" data-arrived={arrived || undefined} style={{ "--gone": TICKS - kept } as CSSProperties}>
      <summary title="The older messages became a summary. Open it to read what was kept.">
        <span className="press-ticks" aria-hidden="true">
          {Array.from({ length: TICKS }, (_, i) => (
            <span
              key={i}
              data-gone={i >= kept || undefined}
              style={{ "--from-end": TICKS - 1 - i, "--tall": wasTall(i).toFixed(2) } as CSSProperties}
            />
          ))}
        </span>
        <span className="press-text">
          <span className="sr-only">Context compacted: </span>
          {/* A model that counts no tokens leaves nothing to measure it from. */}
          {before > after ? `${before.toLocaleString()} → ` : "Compacted to "}
          <strong>{after.toLocaleString()}</strong> tokens
          {lighter > 0 && <span className="press-lighter">{lighter}% lighter</span>}
        </span>
        <ChevronDown size={13} className="press-chev" aria-hidden="true" />
      </summary>
      {summary && (
        <div className="press-summary">
          <Markdown text={summary} />
        </div>
      )}
    </details>
  );
}
