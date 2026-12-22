"use client";

import { ChevronDown, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import type { RunListing } from "@/lib/api";
import { compareLink, findPair } from "@/lib/evalHints";
import { dollars, pct, seconds, tokens } from "@/lib/format";
import { contextTotal, heldNow, type Compaction, type UnderTheHood } from "@/lib/calls";
import { pressed } from "@/lib/press";
import { Markdown } from "../Markdown";
import { useApi } from "../useApi";
import { FillingTicks, Ticks } from "./Feel";
import type { InspectorProps } from "./Inspector";

/** Draft 13: how near the next compaction is, then each one so far: the line drawn across the
 * conversation where it happened, opening to what it cost and the summary the model wrote. */
export function CompactionTab({ data, status }: InspectorProps) {
  const { data: runs } = useApi<RunListing[]>("/api/evals");
  const compactAt = status?.compact_at ?? 200_000;
  const pair = runs ? findPair(runs, "default", "compact-20k") : null;
  const held = heldNow(data);
  const now = held ? contextTotal(held.split) : 0;
  const share = now / compactAt;
  const { compactions } = data;

  return (
    <div className="inspect-stack">
      <section className="panel glass">
        <h1 style={{ margin: 0 }}>
          {compactions.length === 0 ? "No compaction yet" : `Compacted ${compactions.length === 1 ? "once" : `${compactions.length} times`}`}
        </h1>
        <p className="muted small">
          {tokens(now)} of {tokens(compactAt)} tokens: {share > 0 && share < 0.01 ? "under 1%" : pct(share)} of the way to{" "}
          {compactions.length === 0 ? "the first" : "the next"}.
        </p>
        <FillingTicks share={share} />
        {compactions.length === 0 && (
          <p className="muted small compact-how">
            When it fills, the model writes notes on the older messages. Zwans carries on with those and the latest messages,
            word for word. Each time shows here, with its notes.
          </p>
        )}
      </section>

      {/* The latest first, and open: it's the one someone comes to read. */}
      {compactions.map((c, i) => <One key={i} compaction={c} data={data} compactAt={compactAt} latest={i === compactions.length - 1} />).reverse()}

      {pair && (
        <section className="panel glass">
          <h3>From your evals</h3>
          <p className="small">
            On {pair[0].tasks.length} tasks with {pair[0].model}, compacting at 20,000 tokens cost{" "}
            <b>{dollars(pair[1].summary.dollars)}</b> against <b>{dollars(pair[0].summary.dollars)}</b>, and took{" "}
            {Math.round(pair[1].summary.mean_seconds)} s per task against {Math.round(pair[0].summary.mean_seconds)} s. Pass
            rates: {pct(pair[1].summary.pass_rate)} and {pct(pair[0].summary.pass_rate)}.
          </p>
          <Link className="button" href={compareLink(pair[0].name, pair[1].name)}>
            Open the comparison
          </Link>
        </section>
      )}
    </div>
  );
}

function One({ compaction: c, data, compactAt, latest }: { compaction: Compaction; data: UnderTheHood; compactAt: number; latest: boolean }) {
  const [plays, setPlays] = useState(0);
  const { lighter } = pressed(c.tokensBefore, c.tokensAfter);
  const next = data.calls.find((call) => call.n === c.beforeCall);
  return (
    <details className="panel glass compaction" open={latest}>
      <summary>
        <span className="compaction-turn mono muted">turn {c.turn}</span>
        <Ticks key={plays} before={c.tokensBefore} after={c.tokensAfter} fall={latest || plays > 0} />
        <span className="compaction-text">
          {c.tokensBefore > c.tokensAfter && `${c.tokensBefore.toLocaleString()} → `}
          <strong>{c.tokensAfter.toLocaleString()}</strong> tokens
          {lighter > 0 && <span className="hood-lighter">{lighter}% lighter</span>}
        </span>
        <ChevronDown size={14} className="compaction-chev" aria-hidden="true" />
      </summary>
      <div className="compaction-body">
        <div className="compaction-summary">
          <h3>The notes the model wrote</h3>
          {c.summary ? <Markdown text={c.summary} /> : <p className="muted">Not recorded for this session.</p>}
        </div>
        <aside className="small muted">
          <p>
            {/* One that was asked for with /compact comes at any size. */}
            {c.tokensBefore >= compactAt ? `The context had passed ${tokens(compactAt)} tokens.` : `The context held about ${tokens(c.tokensBefore)} tokens.`}{" "}
            Each line above is a slice of it, and those still standing are what was kept.
          </p>
          {c.call && (
            <p>
              Writing the notes took one model call: {seconds(c.call.seconds)}
              {c.call.dollars !== null && `, ${dollars(c.call.dollars)}`}.
            </p>
          )}
          <p>
            {next
              ? `The cache starts again here: call ${next.n} wrote ${tokens(next.cacheWrite)} tokens to it and read ${tokens(next.cacheRead)}.`
              : "The cache starts again here, with the next call."}
          </p>
          <button className="button button-quiet button-small" onClick={() => setPlays((n) => n + 1)}>
            <RotateCcw size={12} aria-hidden="true" /> See it again
          </button>
        </aside>
      </div>
    </details>
  );
}
