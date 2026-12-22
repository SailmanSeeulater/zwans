"use client";

import { ChevronDown, ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useCallback, useMemo, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import type { Leaderboard, LeaderRow } from "@/lib/api";
import { dollars, pct, plural } from "@/lib/format";
import { costScale, nearest, placeLabels, rateTicks, spaced } from "@/lib/leaderboard";
import { CommandLine } from "./CommandLine";
import { ReadyLink } from "./Impact";
import { TokenMissing, useApi, useHasToken } from "./useApi";

const STANDING: Record<LeaderRow["standing"], string> = {
  best: "Top",
  level: "Not clearly different",
  behind: "Clearly behind",
  too_few_tasks: "Too few tasks to tell",
};
const SHOWN_RUNS = 3;

const keyOf = (row: LeaderRow) => [row.agent, row.model, row.effort, row.executor, row.config].join("|");
const whatRan = (row: LeaderRow) =>
  [row.agent, row.model, row.effort, ...(row.executor === "local" ? [] : [row.executor])].join(" · ");
const runLink = (name: string) => `/evals/run/?name=${encodeURIComponent(name)}`;

function setName(board: Leaderboard): string {
  const more = board.tasks.length > 1 ? ", …" : "";
  return `${plural(board.tasks.length, "task")}: ${board.tasks[0]}${more} (${plural(board.runs, "run")})`;
}

/* ---- the pieces the evals and usage charts share */

/** An element's width as it changes, so a chart is drawn at its real size: scaled down to a
 * half-screen window, its labels would be 5px tall. Zero until it's measured. */
export function useWidth(): [(node: HTMLElement | null) => (() => void) | undefined, number] {
  const [width, setWidth] = useState(0);
  const ref = useCallback((node: HTMLElement | null) => {
    if (!node) return;
    const watch = new ResizeObserver(([entry]) => entry && setWidth(Math.round(entry.contentRect.width)));
    watch.observe(node);
    return () => watch.disconnect();
  }, []);
  return [ref, width];
}

/** Where the pointer is over a chart, in the chart's own units. Worked out as a share of the
 * box, so it holds when the window is zoomed. */
export function pointerIn(event: MouseEvent<HTMLElement>, width: number, height: number) {
  const box = event.currentTarget.getBoundingClientRect();
  return { x: ((event.clientX - box.left) / box.width) * width, y: ((event.clientY - box.top) / box.height) * height };
}

/** The keyboard's way through a chart: a slider nobody sees, whose arrow keys move from one
 * mark to the next and whose value is read out. One stop for Tab, however many marks. */
export function Scrub(props: { label: string; count: number; at: number | null; describe: (i: number) => string; onMove: (i: number | null) => void }) {
  const at = props.at ?? props.count - 1;
  if (props.count === 0) return null;
  return (
    <input
      type="range"
      className="ev-scrub"
      min={0}
      max={props.count - 1}
      value={at}
      aria-label={props.label}
      aria-valuetext={props.describe(at)}
      onChange={(event) => props.onMove(Number(event.target.value))}
      onFocus={() => props.onMove(at)}
      onBlur={() => props.onMove(null)}
    />
  );
}

/** What's under the pointer, said beside it. It glides from one mark to the next, and keeps
 * to the side with room. Hidden from screen readers, which get the same from Scrub. */
export function Readout({ x, y, width, height, children }: { x: number; y: number; width: number; height: number; children: ReactNode }) {
  return (
    <div
      className="ev-tip"
      aria-hidden="true"
      data-side={x > width / 2 ? "left" : "right"}
      data-from={y > height / 2 ? "foot" : "top"}
      style={{ "--x": `${x}px`, "--y": `${y}px` } as CSSProperties}
    >
      {children}
    </div>
  );
}

/** A pass rate's 95% range as a band, with the rate itself a tick on it: the band is what's
 * known, so it's the part that's drawn large. Its numbers are always in words beside it. */
export function RangeBar({ rate, low, high, floor = 0 }: { rate: number; low: number; high: number; floor?: number }) {
  const at = (x: number) => `${((Math.max(x, floor) - floor) / (1 - floor)) * 100}%`;
  return (
    <span className="ev-range" aria-hidden="true" style={{ "--low": at(low), "--high": at(high), "--rate": at(rate) } as CSSProperties}>
      <span className="ev-range-band" />
      <span className="ev-range-rate" />
    </span>
  );
}

/** A tick box that says which side of the comparison it's on once it's ticked. */
export function PickBox({ mark, label, checked, onChange }: { mark: string; label: string; checked: boolean; onChange: () => void }) {
  return (
    <label className="ev-pick" data-mark={mark}>
      <input type="checkbox" aria-label={label} checked={checked} onChange={onChange} />
    </label>
  );
}

/**
 * The buttons over a table of things to compare. Ticking fills its two places, A then B, and
 * with both filled the main button arms. While anything is ticked the bar stays in view, so
 * a row far down the table doesn't leave the button behind.
 */
export function CompareBar(props: {
  picked: string[];
  href: string | null;
  need: string;
  idle: string;
  title?: string;
  onClear: () => void;
  children?: ReactNode;
}) {
  const { picked } = props;
  return (
    <div className="ev-bar" data-picked={picked.length > 0 || undefined}>
      <ReadyLink href={props.href} need={props.need} title={props.title} className="ev-compare">
        {props.href ? "Compare A with B" : props.idle}
      </ReadyLink>
      {props.children}
      {picked.length > 0 && (
        <span className="ev-slots">
          {picked.length > 2 ? (
            <span className="ev-slot" data-filled>
              {picked.length} ticked
            </span>
          ) : (
            [0, 1].map((i) => (
              <span key={i} className="ev-slot" data-filled={picked[i] !== undefined || undefined}>
                <b>{"AB"[i]}</b>
                <span key={picked[i]}>{picked[i] ?? "tick another"}</span>
              </span>
            ))
          )}
          <button type="button" className="button button-quiet" onClick={props.onClear}>
            Clear
          </button>
        </span>
      )}
    </div>
  );
}

/** A section folded to one line, which opens to its height. */
export function Fold({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <details className="ev-fold">
      <summary>
        <span>{title}</span>
        {note && <span className="muted">{note}</span>}
        <ChevronDown size={15} aria-hidden="true" />
      </summary>
      <div className="ev-fold-body">{children}</div>
    </details>
  );
}

/* ---- the leaderboard */

/** Everything run on one set of tasks, ranked: how often it passes, and what that costs. */
export function LeaderboardView() {
  const hasToken = useHasToken();
  const { data: boards, error } = useApi<Leaderboard[]>(hasToken ? "/api/evals/leaderboard" : null);
  const [chosen, setChosen] = useState(0);
  const [picked, setPicked] = useState<string[]>([]); // rows to compare, by key
  const [hot, setHot] = useState<number | null>(null); // the row under the pointer, here or in the chart

  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Leaderboard</h1>
        <TokenMissing />
      </main>
    );
  }

  const board = boards?.[Math.min(chosen, boards.length - 1)];
  const rows = board?.rows ?? [];
  const [a, b] = picked.map((key) => rows.find((row) => keyOf(row) === key));
  const toggle = (key: string) =>
    setPicked((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key].slice(-2)));
  const floor = rateTicks(rows.map((row) => row.low))[0] ?? 0;

  return (
    <main className="page page-wide ev">
      <Link href="/evals/" className="back-link">
        <ChevronLeft size={14} aria-hidden="true" /> Eval runs
      </Link>
      <h1>Leaderboard</h1>
      <p className="muted">
        Runs of the same tasks, pooled by what ran and ranked by pass rate, then by cost. Only the same tasks compare
        fairly, so each set of tasks has its own board.
      </p>
      {error && <div className="notice notice-bad">{error}</div>}
      {!boards && !error && <p className="muted">Loading…</p>}
      {boards && boards.length === 0 && (
        <div className="empty-hint">
          <p className="muted">No reports yet. This runs the starter tasks and writes one, for at most $5.</p>
          <CommandLine command="zwans eval run --budget 5" />
        </div>
      )}
      {boards && board && (
        <>
          <div className="row ev-choose">
            <select
              className="select"
              value={boards.indexOf(board)}
              onChange={(e) => {
                setChosen(Number(e.target.value));
                setPicked([]);
                setHot(null);
              }}
              aria-label="Set of tasks"
            >
              {boards.map((each, i) => (
                <option key={each.tasks.join("|")} value={i}>
                  {setName(each)}
                </option>
              ))}
            </select>
          </div>

          <Scatter
            key={board.tasks.join("|")}
            rows={rows}
            hot={hot}
            onHot={setHot}
            picked={picked}
            onPick={(row) => toggle(keyOf(row))}
          />

          <CompareBar
            picked={picked.map((key) => {
              const row = rows.find((each) => keyOf(each) === key);
              return row ? `#${rows.indexOf(row) + 1} ${row.model} · ${row.config}` : key;
            })}
            href={
              a && b
                ? `/evals/compare/?a=${encodeURIComponent(a.runs.at(-1)!)}&b=${encodeURIComponent(b.runs.at(-1)!)}`
                : null
            }
            idle="Compare two rows"
            need="Tick two rows in the table first"
            title="Compares each row's latest run"
            onClear={() => setPicked([])}
          />

          <div className="table-scroll ev-table">
            <table className="table" style={{ minWidth: 880 }}>
              <thead>
                <tr>
                  <th>
                    <span className="sr-only">Compare</span>
                  </th>
                  <th className="num">#</th>
                  <th>What ran</th>
                  <th>
                    Passed, and its 95% range
                    <span className="ev-range-scale" aria-hidden="true">
                      <span>{pct(floor)}</span>
                      <span>100%</span>
                    </span>
                  </th>
                  <th className="num">Cost per attempt</th>
                  <th className="num">Seconds</th>
                  <th className="num">Model calls</th>
                  <th className="ev-against">Against the top row</th>
                </tr>
              </thead>
              <tbody onMouseLeave={() => setHot(null)}>
                {rows.map((row, i) => {
                  const key = keyOf(row);
                  const side = picked.indexOf(key);
                  return (
                    <tr key={key} data-hot={hot === i || undefined} data-picked={side >= 0 || undefined} onMouseEnter={() => setHot(i)}>
                      <td>
                        <PickBox
                          mark={side >= 0 ? "AB"[side]! : ""}
                          label={`Compare ${whatRan(row)}, config ${row.config}`}
                          checked={side >= 0}
                          onChange={() => toggle(key)}
                        />
                      </td>
                      <td className="num">
                        <span className="ev-rank" data-frontier={row.frontier || undefined}>
                          {i + 1}
                        </span>
                      </td>
                      <td style={{ minWidth: 220 }}>
                        {whatRan(row)}
                        <div className="muted ev-sub">
                          config {row.config} ·{" "}
                          {row.runs.slice(-SHOWN_RUNS).map((name, j) => (
                            <span key={name}>
                              {j > 0 && ", "}
                              <Link className="ev-link" href={runLink(name)}>
                                {name}
                              </Link>
                            </span>
                          ))}
                          {row.runs.length > SHOWN_RUNS && ` and ${row.runs.length - SHOWN_RUNS} earlier`}
                        </div>
                      </td>
                      <td className="ev-range-cell">
                        <RangeBar rate={row.pass_rate} low={row.low} high={row.high} floor={floor} />
                        <span className="ev-range-words">
                          <span>
                            <strong>{pct(row.pass_rate)}</strong>{" "}
                            <span className="muted">
                              {row.passed}/{row.attempts}
                            </span>
                          </span>
                          <span>
                            {pct(row.low)} to {pct(row.high)}
                          </span>
                        </span>
                      </td>
                      <td className="num">{dollars(row.mean_dollars)}</td>
                      <td className="num">{row.mean_seconds.toFixed(0)}</td>
                      <td className="num">{row.mean_model_calls.toFixed(1)}</td>
                      <td>
                        {row.standing === "best" ? (
                          <span className="pill" title="Ranked first: the highest pass rate, then the lowest cost">
                            {STANDING.best}
                          </span>
                        ) : (
                          STANDING[row.standing]
                        )}
                        {row.frontier && row.standing !== "best" && (
                          <div className="muted ev-sub">nothing cheaper passes as often</div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Fold title="How to read the range and the last column">
            <p>
              The range is where the true pass rate most likely lies, given how many attempts there were: few attempts,
              wide range.
            </p>
            <p>
              The last column compares each row with the top one, task by task. &ldquo;Not clearly different&rdquo; means
              that can&apos;t tell the two apart, so run more repeats before calling a winner. &ldquo;Clearly
              behind&rdquo; means it passes less often on enough of the same tasks that luck is an unlikely reason, even
              where the ranges overlap.
            </p>
          </Fold>
        </>
      )}
    </main>
  );
}

const PAD = { left: 48, right: 26, top: 34, bottom: 42 }; // the top leaves room for the axis title
const REACH = 70; // how near a dot the pointer has to be
const TICK_ROOM = 56; // a dollar label's width, and some air

/** Cost against pass rate, one numbered dot per row, each on the band its true rate most
 * likely lies in. Up and to the left is better. */
function Scatter(props: {
  rows: LeaderRow[];
  hot: number | null;
  onHot: (i: number | null) => void;
  picked: string[];
  onPick: (row: LeaderRow) => void;
}) {
  const { rows, hot, onHot } = props;
  const [ref, width] = useWidth();
  const height = Math.round(Math.min(330, Math.max(250, width * 0.3)));
  const scale = useMemo(() => costScale(rows.map((row) => row.mean_dollars)), [rows]);
  // From the ranges' low ends: from the rates, a range of 21% to 100% was drawn as 90% to 100%.
  const rates = useMemo(() => rateTicks(rows.map((row) => row.low)), [rows]);
  const floor = rates[0] ?? 0;
  const x = (cost: number) => PAD.left + scale.at(cost) * (width - PAD.left - PAD.right);
  const y = (rate: number) => PAD.top + (1 - (Math.max(rate, floor) - floor) / (1 - floor)) * (height - PAD.top - PAD.bottom);
  const points = rows.map((row) => ({ x: x(row.mean_dollars), y: y(row.pass_rate) }));
  const labels = placeLabels(
    points,
    rows.map((_, i) => String(i + 1)),
    { width: width - 4, height: height - PAD.bottom },
    rows.map((row, i) => ({ x: points[i]!.x, y1: y(row.high), y2: y(row.low) })),
  );
  const frontier = rows.filter((row) => row.frontier).sort((p, q) => p.mean_dollars - q.mean_dollars);
  // The best pass rate each amount of money buys: it holds until something dearer beats it,
  // so it goes along and then up, never on a slope through costs nothing ran at.
  const edge = frontier
    .map((row, i) => (i ? `H${x(row.mean_dollars)}V${y(row.pass_rate)}` : `M${x(row.mean_dollars)},${y(row.pass_rate)}`))
    .join("");
  const active = hot === null ? undefined : rows[hot];
  const under = (event: MouseEvent<HTMLElement>) => nearest(points, pointerIn(event, width, height), REACH);

  return (
    <figure className="ev-figure">
      <div
        ref={ref}
        className="ev-plot"
        style={{ height, cursor: hot === null ? undefined : "pointer" }}
        onPointerMove={(event) => {
          const i = under(event);
          onHot(i < 0 ? null : i);
        }}
        onPointerLeave={() => onHot(null)}
        onClick={(event) => {
          // Found again, not taken from the hover: a finger presses without hovering first.
          const row = rows[under(event)];
          if (row) props.onPick(row);
        }}
      >
        {width > 0 && (
          <svg className="ev-svg" width={width} height={height} aria-hidden="true" data-hot={active ? "" : undefined}>
            {rates.map((rate) => (
              <g key={rate}>
                <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(rate)} y2={y(rate)} />
                <text x={PAD.left - 8} y={y(rate) + 4} textAnchor="end">
                  {pct(rate)}
                </text>
              </g>
            ))}
            {spaced(scale.ticks, x, TICK_ROOM).map((tick) => (
              <text key={tick} x={x(tick)} y={height - PAD.bottom + 18} textAnchor="middle">
                {dollars(tick)}
              </text>
            ))}
            <text x={width - PAD.right} y={height - 6} textAnchor="end">
              Cost per attempt{scale.log ? " (each step is a multiple)" : ""}
            </text>
            <text x={PAD.left} y={14}>
              Pass rate
            </text>
            {active && (
              // Its range carried right across, to see which other rows it takes in.
              <rect
                className="ev-reach"
                x={PAD.left}
                width={width - PAD.left - PAD.right}
                y={y(active.high)}
                height={Math.max(1, y(active.low) - y(active.high))}
              />
            )}
            {frontier.length > 1 && (
              <>
                <path className="ev-line" d={edge} pathLength={1} />
                <path className="ev-light" d={edge} pathLength={1} />
              </>
            )}
            {rows.map((row, i) => (
              <line
                key={keyOf(row)}
                className="ev-band"
                data-hot={hot === i || undefined}
                x1={points[i]!.x}
                x2={points[i]!.x}
                y1={y(row.high)}
                y2={y(row.low)}
                style={{ "--i": i, transformOrigin: `${points[i]!.x}px ${points[i]!.y}px` } as CSSProperties}
              />
            ))}
            {rows.map((row, i) => {
              const label = labels[i]!;
              const side = props.picked.indexOf(keyOf(row));
              return (
                <g key={keyOf(row)} className="ev-dot" data-hot={hot === i || undefined} data-picked={side >= 0 || undefined} style={{ "--i": i } as CSSProperties}>
                  {label.led && <line className="ev-lead" x1={points[i]!.x} y1={points[i]!.y} x2={label.x} y2={label.y} pathLength={1} />}
                  {side >= 0 && <circle className="ev-ring" cx={points[i]!.x} cy={points[i]!.y} r={11} />}
                  <circle className="ev-mark" data-frontier={row.frontier || undefined} cx={points[i]!.x} cy={points[i]!.y} r={6} />
                  <text x={label.x} y={label.y + 4} textAnchor="middle">
                    {i + 1}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
        <Scrub
          label="Rows on the chart"
          count={rows.length}
          at={hot}
          onMove={onHot}
          describe={(i) => {
            const row = rows[i]!;
            return `#${i + 1} ${whatRan(row)}, config ${row.config}: ${pct(row.pass_rate)}, 95% range ${pct(row.low)} to ${pct(row.high)}, ${dollars(row.mean_dollars)} per attempt`;
          }}
        />
        {active && hot !== null && (
          <Readout x={points[hot]!.x} y={points[hot]!.y} width={width} height={height}>
            <strong>
              {pct(active.low)} to {pct(active.high)}
            </strong>
            <span>
              {pct(active.pass_rate)} passed, {active.passed} of {active.attempts}
            </span>
            <span>{dollars(active.mean_dollars)} per attempt</span>
            <span className="muted">
              #{hot + 1} {whatRan(active)}
              <br />
              config {active.config}
            </span>
          </Readout>
        )}
      </div>
      <figcaption className="ev-key">
        <span>
          <i className="ev-key-dot" data-frontier /> Nothing cheaper passes as often
        </span>
        <span>
          <i className="ev-key-dot" /> Something does
        </span>
        <span>
          <i className="ev-key-band" /> 95% range
        </span>
      </figcaption>
    </figure>
  );
}
