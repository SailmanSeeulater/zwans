"use client";

import { Maximize2 } from "lucide-react";
import { useState, type CSSProperties, type ReactNode } from "react";
import type { SessionStatus } from "@/lib/api";
import {
  askedFor,
  cacheHitRate,
  contextTotal,
  grown,
  heldNow,
  latestTurnCall,
  type Compaction,
  type ContextSplit,
  type ModelCall,
  type UnderTheHood as Data,
} from "@/lib/calls";
import { dollars, pct, seconds, tokens } from "@/lib/format";
import { pressed } from "@/lib/press";
import { Rolling } from "./Impact";
import { ZMark } from "./Working";
import { Ticks, useJustNow, useNow } from "./inspector/Feel";
import type { InspectorTab } from "./inspector/Inspector";

export const PARTS = [
  { key: "system", label: "System prompt", color: "var(--s1)", ink: "var(--on-s1)", about: "Zwans's instructions to the model" },
  { key: "tools", label: "Tool definitions", color: "var(--s2)", ink: "var(--on-s2)", about: "What each tool is called, does and takes" },
  { key: "messages", label: "Messages", color: "var(--s3)", ink: "var(--on-s3)", about: "What you and the model said" },
  { key: "tool_results", label: "Tool results", color: "var(--s4)", ink: "var(--on-s4)", about: "What tools sent back: files, command output" },
] as const;

const CALLS_SHOWN = 5; // the rest of a long turn is in the inspector

interface Props {
  data: Data;
  status: SessionStatus | null;
  onOpen: (tab: InspectorTab) => void;
}

/** The right-hand panel: what the model is being sent, call by call, and what it costs. */
export function UnderTheHood({ data, status, onOpen }: Props) {
  const { calls, compactions } = data;
  const compactAt = status?.compact_at ?? 200_000;
  const compacted = compactions.at(-1);

  return (
    <div className="inspector hood">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>Under the hood</h2>
        {status && (
          <span className={status.demo ? "pill" : "pill pill-quiet"}>{status.demo ? "Scripted model" : status.model}</span>
        )}
      </div>

      <Card title="What's in context" label="Open the context map" onOpen={() => onOpen("context")}>
        <InContext data={data} compactAt={compactAt} />
      </Card>

      <CallsCard data={data} running={status?.running ?? false} onOpen={() => onOpen("calls")} />

      <Card title="Cost so far" label="Open cost and cache" onOpen={() => onOpen("cost")}>
        <div className="hood-pair">
          <span className="stat-value">
            <Rolling value={dollars(status?.dollars ?? 0)} />
          </span>
          <span className="hood-cached">
            {calls.length > 0 ? (
              <>
                <span className="hood-cached-value">
                  <Rolling value={pct(cacheHitRate(calls))} />
                </span>{" "}
                of input from the cache
              </>
            ) : (
              "Nothing sent yet"
            )}
          </span>
        </div>
      </Card>

      {compacted && (
        <Card
          title={compactions.length === 1 ? "Compacted once" : `Compacted ${compactions.length} times`}
          label="Open compaction"
          onOpen={() => onOpen("compaction")}
        >
          <LastCompaction key={compactions.length} compaction={compacted} />
        </Card>
      )}

      <div className="sidebar-spacer" />
      <button className="button" onClick={() => onOpen("context")}>
        <Maximize2 size={14} aria-hidden="true" />
        Open the inspector
      </button>
    </div>
  );
}

/** A part of the panel that opens a view of the inspector. Its heading is the button and
 * covers the whole of it, so what's inside can still be read, and have controls of its own. */
function Card({ title, label, onOpen, children }: { title: ReactNode; label: string; onOpen: () => void; children: ReactNode }) {
  return (
    <section className="hood-card">
      <h3 className="hood-title">
        {title}
        <button className="hood-open" onClick={onOpen} aria-label={label} title={label}>
          <Maximize2 size={12} aria-hidden="true" />
        </button>
      </h3>
      {children}
    </section>
  );
}

type PartKey = keyof ContextSplit;

function InContext({ data, compactAt }: { data: Data; compactAt: number }) {
  const [looking, setLooking] = useState<PartKey | null>(null);
  const latest = latestTurnCall(data.calls);
  const held = heldNow(data);
  if (!latest || !held) {
    return (
      <>
        <div className="ctx-bar ctx-bar-empty" aria-hidden="true" />
        <p className="muted small">After the first model call, this shows what the request held and how much room is left.</p>
      </>
    );
  }
  const { split, estimated } = held;
  const total = contextTotal(split);
  const gained = estimated ? null : grown(data.calls);
  const gain = gained ? contextTotal(gained) : 0;
  const share = total / compactAt;
  const part = PARTS.find((p) => p.key === looking);

  return (
    <>
      <div className="row ctx-total">
        <span className="stat-value">
          <Rolling value={total.toLocaleString()} />
        </span>
        <span className="muted small">tokens{estimated && ", estimated"}</span>
        {gain > 0 && gain < total && <Gain key={latest.n} call={latest} gain={gain} />}
      </div>
      <div className="ctx-bar" data-looking={looking ? "" : undefined} onPointerLeave={() => setLooking(null)} aria-hidden="true">
        {PARTS.map((p) => (
          <span
            key={p.key}
            className="ctx-part"
            data-on={looking === p.key || undefined}
            data-none={split[p.key] <= 0 || undefined}
            style={{ flexGrow: split[p.key] / (total || 1), background: p.color }}
            onPointerEnter={() => setLooking(p.key)}
          >
            {gained && gained[p.key] > 0 && gain < total && (
              <Arrival key={latest.n} call={latest} share={gained[p.key] / split[p.key]} />
            )}
          </span>
        ))}
      </div>
      <ul className="ctx-parts" onPointerLeave={() => setLooking(null)}>
        {PARTS.map((p) => (
          <li key={p.key}>
            <button
              type="button"
              className="ctx-key"
              data-on={looking === p.key || undefined}
              onPointerEnter={() => setLooking(p.key)}
              onFocus={() => setLooking(p.key)}
              onBlur={() => setLooking(null)}
              onClick={() => setLooking(p.key)}
              aria-label={`${p.label}: ${split[p.key].toLocaleString()} tokens, ${pct(split[p.key] / (total || 1))} of the context. ${p.about}.`}
            >
              <span className="swatch" style={{ background: p.color }} />
              <span className="ctx-key-name">{p.label}</span>
              <span className="mono muted">{tokens(split[p.key])}</span>
            </button>
          </li>
        ))}
      </ul>
      {/* One place for both, so looking at a part doesn't move what's under it. */}
      <p className="ctx-says small" aria-hidden={part ? true : undefined}>
        {part ? (
          <span key={part.key} className="ctx-says-in">
            <strong>{pct(split[part.key] / (total || 1))}</strong>{" "}
            <span className="muted">
              {part.about}
              {gained && gained[part.key] > 0 && gain < total ? `. ${tokens(gained[part.key])} new` : ""}
            </span>
          </span>
        ) : (
          <span key="room" className="ctx-says-in muted" title={`Older messages become a summary at ${compactAt.toLocaleString()} tokens`}>
            <span className="ctx-room" aria-hidden="true" data-soon={share >= 0.85 || undefined}>
              <span style={{ scale: `${Math.min(1, Math.max(share, 0.012))} 1` }} />
            </span>
            {share < 0.01 ? "Under 1%" : pct(share)} of the way to compacting
          </span>
        )}
      </p>
    </>
  );
}

/** What the last call added to the context, landing as it's counted. */
function Gain({ call, gain }: { call: ModelCall; gain: number }) {
  const fresh = useJustNow(call.endedAt);
  return (
    <span className="ctx-gain" data-fresh={fresh || undefined} title="New since the call before">
      +{tokens(gain)}
    </span>
  );
}

/** The new end of a part of the bar: it comes in lit, then takes the part's own colour. */
function Arrival({ call, share }: { call: ModelCall; share: number }) {
  const fresh = useJustNow(call.endedAt);
  return fresh ? <span className="ctx-arrival" style={{ width: `${Math.min(1, share) * 100}%` }} /> : null;
}

function CallsCard({ data, running, onOpen }: { data: Data; running: boolean; onOpen: () => void }) {
  const { calls, asking } = data;
  const turn = calls.at(-1)?.turn ?? 0;
  const all = calls.filter((c) => c.turn === turn);
  const shown = all.slice(-CALLS_SHOWN);
  const earlier = all.length - shown.length;
  const longest = Math.max(...all.map((c) => c.seconds), 0.001);
  const waiting = running && asking !== null;
  return (
    <Card title={turn ? `Model calls in turn ${turn}` : "Model calls"} label="Open the call waterfall" onOpen={onOpen}>
      {shown.length === 0 && !waiting && (
        <p className="muted small">Each request to the model shows here as it happens: what it asked for, and how long it took.</p>
      )}
      {(shown.length > 0 || waiting) && (
        <ol className="calls">
          {earlier > 0 && <li className="calls-earlier muted small">{earlier} earlier in the inspector</li>}
          {shown.map((c) => (
            <CallRow key={c.n} call={c} longest={longest} />
          ))}
          {waiting && <Asking key={`asking-${calls.length}`} n={calls.length + 1} since={asking.since} />}
        </ol>
      )}
    </Card>
  );
}

/** One request and its answer. The line above it is lit for as long as it took, against the
 * turn's longest. */
function CallRow({ call: c, longest }: { call: ModelCall; longest: number }) {
  const fresh = useJustNow(c.endedAt);
  return (
    <li
      className="call-row"
      data-fresh={fresh || undefined}
      data-failed={c.toolError || undefined}
      style={{ "--long": (c.seconds / longest).toFixed(3) } as CSSProperties}
      title={c.toolError ? "A tool it asked for failed" : undefined}
    >
      <span className="mono muted">#{c.n}</span>
      <span className={`call-row-name ${c.toolError ? "status-failed" : ""}`}>{askedFor(c)}</span>
      <span className="mono muted">{seconds(c.seconds)}</span>
      <span className="call-row-sub">
        in {tokens(c.input + c.cacheWrite)} · cached {tokens(c.cacheRead)} · out {tokens(c.output)}
      </span>
    </li>
  );
}

/** The request that's out now, with its clock. The row it becomes takes its place. */
function Asking({ n, since }: { n: number; since: number }) {
  const now = useNow(true);
  const waited = Number.isFinite(since) ? Math.max(0, now - since) / 1000 : null;
  return (
    <li className="call-row call-asking">
      <span className="mono muted">#{n}</span>
      <span className="call-row-name">
        <ZMark size={11} /> Asking the model
      </span>
      <span className="mono muted">{waited !== null && waited >= 1 ? `${Math.floor(waited)} s` : ""}</span>
    </li>
  );
}

function LastCompaction({ compaction: { tokensBefore, tokensAfter, at } }: { compaction: Compaction }) {
  const fresh = useJustNow(at);
  const { lighter } = pressed(tokensBefore, tokensAfter);
  return (
    <>
      <Ticks before={tokensBefore} after={tokensAfter} fall={fresh} />
      <p className="small hood-squeezed">
        {tokensBefore > tokensAfter && `${tokensBefore.toLocaleString()} → `}
        <strong>{tokensAfter.toLocaleString()}</strong> tokens
        {lighter > 0 && <span className="hood-lighter">{lighter}% lighter</span>}
      </p>
    </>
  );
}
