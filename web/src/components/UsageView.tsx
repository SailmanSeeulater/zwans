"use client";

import { useState, type CSSProperties } from "react";
import { dollars, plural, tokens } from "@/lib/format";
import {
  axisTicks,
  bucketLabel,
  KINDS,
  labelled,
  PERIODS,
  type Period,
  type Usage,
  type UsageBucket,
  type UsageTotal,
} from "@/lib/usage";
import { radioKeys } from "./Actions";
import { Rolling } from "./Impact";
import { Fold, pointerIn, Readout, Scrub, useWidth } from "./LeaderboardView";
import { UsageCalendar } from "./UsageCalendar";
import { TokenMissing, useApi, useHasToken } from "./useApi";

type Measure = "tokens" | "dollars";
const REFRESH_MS = 15_000;

const H = 260;
const PAD = { left: 58, right: 14, top: 18, bottom: 32 };
const LABEL_ROOM = 88; // a bar's name under it, and some air

/** Tokens and dollars across every session, by day, week, month and year. */
export function UsageView() {
  const hasToken = useHasToken();
  const { data, error } = useApi<Usage>(hasToken ? "/api/usage" : null, REFRESH_MS);
  const [period, setPeriod] = useState<Period>("day");
  const [measure, setMeasure] = useState<Measure>("tokens");
  const [hot, setHot] = useState<string | null>(null); // the bucket under the pointer, in the chart or the table

  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Usage</h1>
        <TokenMissing />
      </main>
    );
  }

  const chosen = PERIODS.find((p) => p.id === period) ?? PERIODS[0]!;
  const buckets = data?.series[period] ?? [];
  const used = [...buckets].reverse().filter((b) => b.calls > 0);
  const all = data?.totals.all;

  const choosePeriod = (next: Period) => {
    setPeriod(next);
    setHot(null);
  };

  return (
    <main className="page ev">
      <h1>Usage</h1>
      <p className="muted">Tokens and cost across every session and chat on this machine, at today&apos;s prices.</p>
      {error && <div className="notice notice-bad">{error}</div>}
      {!data && !error && <p className="muted">Loading…</p>}
      {data && all && all.calls === 0 && (
        <div className="panel glass muted">Nothing yet. Once a session has made a model call, it shows up here.</div>
      )}

      {data && (
        <div className="usage-tiles">
          {PERIODS.map((p) => (
            <Tile key={p.id} label={p.current} total={data.totals[p.id]} measure={measure} on={all!.calls > 0 && p.id === period} />
          ))}
          <Tile label="All time" total={data.totals.all} measure={measure} since={data.first} />
        </div>
      )}

      {data && all && all.calls > 0 && (
        <>
          <div className="row usage-controls">
            <div className="segmented" role="radiogroup" aria-label="Group by" onKeyDown={radioKeys}>
              {PERIODS.map((p) => (
                <button key={p.id} role="radio" aria-checked={period === p.id} tabIndex={period === p.id ? 0 : -1} onClick={() => choosePeriod(p.id)}>
                  {p.name}
                </button>
              ))}
            </div>
            <div className="segmented" role="radiogroup" aria-label="Show" onKeyDown={radioKeys}>
              <button role="radio" aria-checked={measure === "tokens"} tabIndex={measure === "tokens" ? 0 : -1} onClick={() => setMeasure("tokens")}>
                Tokens
              </button>
              <button role="radio" aria-checked={measure === "dollars"} tabIndex={measure === "dollars" ? 0 : -1} onClick={() => setMeasure("dollars")}>
                Cost
              </button>
            </div>
          </div>

          <Bars key={period} buckets={buckets} period={period} measure={measure} hot={hot} onHot={setHot} />
          {measure === "dollars" && all.unpriced_calls > 0 && (
            <p className="muted small">{plural(all.unpriced_calls, "call")} ran on a model with no known price, and add nothing here.</p>
          )}

          <h2>What the tokens were, {chosen.current.toLowerCase()}</h2>
          <Split total={data.totals[period]} />

          {data.calendar && (
            <>
              <h2>The past year, day by day</h2>
              <UsageCalendar data={data.calendar} measure={measure} />
            </>
          )}

          <div className="ev-gap" />
          <Fold title={`By ${chosen.id}`} note={`${plural(used.length, chosen.id)} with any use`}>
            <div className="table-scroll ev-table">
              <table className="table usage-table">
                <thead>
                  <tr>
                    <th>{chosen.each}</th>
                    <Heads />
                  </tr>
                </thead>
                <tbody onMouseLeave={() => setHot(null)}>
                  {used.map((b) => (
                    <tr key={b.start} data-hot={hot === b.start || undefined} onMouseEnter={() => setHot(b.start)}>
                      <td>{bucketLabel(b.start, period)}</td>
                      <Numbers total={b} />
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {used.length < buckets.length && (
              <p className="small" style={{ marginTop: 8 }}>
                {period === "year" ? "Years" : `The last ${buckets.length} ${chosen.name.toLowerCase()}`} with nothing used
                are left out.
              </p>
            )}
          </Fold>
          <Fold title="By model, all time" note={plural(data.models.length, "model")}>
            <div className="table-scroll ev-table">
              <table className="table usage-table">
                <thead>
                  <tr>
                    <th>Model</th>
                    <Heads />
                  </tr>
                </thead>
                <tbody>
                  {data.models.map((m) => (
                    <tr key={m.model}>
                      <td className="mono">{m.model}</td>
                      <Numbers total={m} />
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {all.unpriced_calls > 0 && (
              <p className="small" style={{ marginTop: 8 }}>
                {plural(all.unpriced_calls, "call")} ran on a model with no known price, so they add tokens and no cost.
                Give a hosted model&apos;s price under <span className="mono">prices</span> in its provider&apos;s config.
              </p>
            )}
          </Fold>
        </>
      )}
      {data && (
        <Fold title="What's counted">
          <p>
            Every session and chat on this machine, deleted ones included. Models running on this machine cost nothing.
            Eval runs and rooms keep their own totals and aren&apos;t counted here.
          </p>
        </Fold>
      )}
    </main>
  );
}

/** A period's total: what the switch says to show is the big number, and the other is under it. */
function Tile({ label, total, measure, on, since }: { label: string; total: UsageTotal; measure: Measure; on?: boolean; since?: string | null }) {
  const byTokens = measure === "tokens";
  return (
    <div className="panel glass usage-tile" data-on={on || undefined}>
      <span className="stat-label">{label}</span>
      <span className="stat-value" title={`${total.tokens.toLocaleString()} tokens`}>
        <Rolling value={byTokens ? tokens(total.tokens) : dollars(total.dollars)} />
      </span>
      <span className="muted small">
        {byTokens ? `tokens · ${dollars(total.dollars)}` : `for ${tokens(total.tokens)} tokens`}
        <br />
        {plural(total.calls, "call")} in {plural(total.sessions, "session")}
        {since ? ` since ${since}` : ""}
      </span>
    </div>
  );
}

function Heads() {
  return (
    <>
      <th>Tokens</th>
      {KINDS.map((k) => (
        <th key={k.key}>{k.label}</th>
      ))}
      <th>Cost</th>
      <th>Model calls</th>
      <th>Sessions</th>
    </>
  );
}

function Numbers({ total }: { total: UsageTotal }) {
  return (
    <>
      <td className="num">{total.tokens.toLocaleString()}</td>
      {KINDS.map((k) => (
        <td key={k.key} className="num">
          {total[k.key].toLocaleString()}
        </td>
      ))}
      <td className="num">{total.unpriced_calls === total.calls && total.calls > 0 ? "–" : dollars(total.dollars)}</td>
      <td className="num">{total.calls.toLocaleString()}</td>
      <td className="num">{total.sessions.toLocaleString()}</td>
    </>
  );
}

/** How a period's tokens divide into the four kinds: one bar, with its numbers beside it.
 * Pointing at a part, or at its name, brings it out of the rest. */
function Split({ total }: { total: UsageTotal }) {
  const [hot, setHot] = useState<string | null>(null);
  if (total.tokens === 0) return <p className="muted small">Nothing used.</p>;
  const share = (n: number) => `${Math.round((n / total.tokens) * 100)}%`;
  return (
    <div className="panel glass ev-split" data-hot={hot ? "" : undefined} onMouseLeave={() => setHot(null)}>
      <div className="ev-split-bar" aria-hidden="true">
        {KINDS.map(
          (k) =>
            total[k.key] > 0 && (
              <span key={k.key} data-hot={hot === k.key || undefined} style={{ flexGrow: total[k.key], background: k.color }} onMouseEnter={() => setHot(k.key)} />
            ),
        )}
      </div>
      <ul className="ev-split-key">
        {KINDS.map((k) => (
          <li key={k.key} data-hot={hot === k.key || undefined} onMouseEnter={() => setHot(k.key)}>
            <span className="swatch" style={{ background: k.color }} />
            {k.label} <strong>{tokens(total[k.key])}</strong> <span className="muted">{share(total[k.key])}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One bar a bucket: its tokens or its cost. A single series, so one colour and no legend. */
function Bars(props: {
  buckets: UsageBucket[];
  period: Period;
  measure: Measure;
  hot: string | null;
  onHot: (start: string | null) => void;
}) {
  const { buckets, period, measure, onHot } = props;
  const [ref, width] = useWidth();
  const value = (b: UsageBucket) => (measure === "tokens" ? b.tokens : b.dollars);
  const show = (n: number) => (measure === "tokens" ? tokens(n) : dollars(n));
  const ticks = axisTicks(Math.max(0, ...buckets.map(value)));
  const top = ticks.at(-1) ?? 1;
  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = H - PAD.top - PAD.bottom;
  const slot = plotW / Math.max(1, buckets.length);
  const barW = Math.min(24, Math.max(3, slot - 4));
  const y = (n: number) => PAD.top + plotH - (n / top) * plotH;
  const middle = (i: number) => PAD.left + (i + 0.5) * slot;
  const names = labelled(buckets.length, Math.max(2, Math.min(8, Math.floor(plotW / LABEL_ROOM))));
  const at = props.hot === null ? -1 : buckets.findIndex((b) => b.start === props.hot);
  const active = buckets[at];
  const label = (b: UsageBucket) => `${period === "week" ? "Week of " : ""}${bucketLabel(b.start, period)}`;

  return (
    <div
      ref={ref}
      className="ev-plot"
      style={{ height: H }}
      onPointerMove={(event) => {
        // The whole column answers, so a short bar is as easy to point at as a tall one.
        const i = Math.floor((pointerIn(event, width, H).x - PAD.left) / slot);
        onHot(buckets[Math.max(0, Math.min(buckets.length - 1, i))]?.start ?? null);
      }}
      onPointerLeave={() => onHot(null)}
    >
      {width > 0 && (
        <svg className="ev-svg" width={width} height={H} aria-hidden="true">
          <clipPath id="usage-plot">
            <rect x={PAD.left} y={0} width={plotW} height={PAD.top + plotH} />
          </clipPath>
          {ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
              <text x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
                {show(t)}
              </text>
            </g>
          ))}
          {active && <rect className="ev-column" x={middle(at) - slot / 2} y={PAD.top} width={slot} height={plotH} rx={4} />}
          {/* Each bar is full height and slid down behind the baseline, so going from tokens
              to cost only moves it, and its rounded top keeps its shape. */}
          <g clipPath="url(#usage-plot)">
            {buckets.map((b, i) => {
              const tall = value(b) > 0 ? Math.max(3, (value(b) / top) * plotH) : 0;
              return (
                <g key={b.start} className="ev-bar-in" style={{ "--along": i / buckets.length } as CSSProperties}>
                  <rect
                    className="ev-usage"
                    data-hot={i === at || undefined}
                    x={middle(i) - barW / 2}
                    y={PAD.top}
                    width={barW}
                    height={plotH + 8}
                    rx={Math.min(4, barW / 2)}
                    style={{ transform: `translateY(${tall ? plotH - tall : plotH + 10}px)` }}
                  />
                </g>
              );
            })}
          </g>
          {buckets.map(
            (b, i) =>
              names.has(i) && (
                <text key={b.start} x={middle(i)} y={H - 10} textAnchor={i === buckets.length - 1 && slot < 40 ? "end" : "middle"} dx={i === buckets.length - 1 && slot < 40 ? slot / 2 : 0}>
                  {bucketLabel(b.start, period)}
                </text>
              ),
          )}
        </svg>
      )}
      <Scrub
        label={`${measure === "tokens" ? "Tokens" : "Cost"} by ${period}`}
        count={buckets.length}
        at={at < 0 ? null : at}
        describe={(i) => `${label(buckets[i]!)}: ${buckets[i]!.tokens.toLocaleString()} tokens, ${dollars(buckets[i]!.dollars)}`}
        onMove={(i) => onHot(i === null ? null : (buckets[i]?.start ?? null))}
      />
      {active && (
        <Readout x={middle(at)} y={Math.max(PAD.top + 14, Math.min(H * 0.45, y(value(active))))} width={width} height={H}>
          <strong>{measure === "tokens" ? `${active.tokens.toLocaleString()} tokens` : dollars(active.dollars)}</strong>
          <span>
            {label(active)} · {measure === "tokens" ? dollars(active.dollars) : `${active.tokens.toLocaleString()} tokens`}
          </span>
          {active.tokens > 0 &&
            KINDS.map((k) => (
              <span key={k.key} className="muted">
                <span className="swatch" style={{ background: k.color }} />
                {k.label} {active[k.key].toLocaleString()}
              </span>
            ))}
          <span className="muted">
            {plural(active.calls, "call")} in {plural(active.sessions, "session")}
          </span>
        </Readout>
      )}
    </div>
  );
}
