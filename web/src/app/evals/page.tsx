"use client";

import { ArrowRight, ChevronDown } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, type CSSProperties, type MouseEvent } from "react";
import { CommandLine } from "@/components/CommandLine";
import { CompareBar, PickBox, pointerIn, RangeBar, Readout, Scrub, useWidth } from "@/components/LeaderboardView";
import { TokenMissing, useApi, useHasToken } from "@/components/useApi";
import type { RunListing } from "@/lib/api";
import { pct, plural, spent } from "@/lib/format";
import { bySet, nearest, passRange } from "@/lib/leaderboard";
import { bucketLabel, labelled } from "@/lib/usage";

const ROWS_SHOWN = 12; // before "show the rest"
const SETS_SHOWN = 4;

/** Runs of the same task set belong together: a pass rate on easy tasks says nothing about
 * one on hard tasks. A set is named by its size and its first task. */
function setName(run: RunListing): string {
  const more = run.tasks.length > 1 ? ", …" : "";
  return `${plural(run.tasks.length, "task")}: ${run.tasks[0] ?? ""}${more}`;
}
const runLink = (name: string) => `/evals/run/?name=${encodeURIComponent(name)}`;

export default function RunsPage() {
  const hasToken = useHasToken();
  const { data: runs, error } = useApi<RunListing[]>(hasToken ? "/api/evals" : null);
  const [picked, setPicked] = useState<string[]>([]);
  const [set, setSet] = useState<string | null>(null); // the task set on show, or all of them
  const [allSets, setAllSets] = useState(false);
  const [allRows, setAllRows] = useState(false);
  const [hot, setHot] = useState<string | null>(null); // the run under the pointer, here or in the chart
  // The sets with the most runs first: they have the most to say over time.
  const sets = useMemo(() => bySet(runs ?? []).sort((p, q) => q.runs.length - p.runs.length), [runs]);

  const toggle = (name: string) =>
    setPicked((current) => (current.includes(name) ? current.filter((n) => n !== name) : [...current, name]));

  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Evals</h1>
        <TokenMissing />
      </main>
    );
  }

  const [a, b] = picked.length === 2 ? picked : [];
  const inSet = sets.find((each) => each.key === set);
  const listed = [...(inSet?.runs ?? runs ?? [])].reverse();
  const rows = allRows ? listed : listed.slice(0, ROWS_SHOWN);
  const chips = allSets ? sets : sets.filter((each, i) => i < SETS_SHOWN || each.key === set);
  return (
    <main className="page page-wide ev">
      <h1>Evals</h1>
      <p className="muted">
        Runs from <code>evals/reports/</code>. Tick two to compare them, or several for a task matrix.
      </p>
      {error && <div className="notice notice-bad">{error}</div>}
      {!runs && !error && <p className="muted">Loading…</p>}
      {runs && runs.length === 0 && (
        <div className="empty-hint">
          <p className="muted">No reports yet. This runs the starter tasks and writes one, for at most $5.</p>
          <CommandLine command="zwans eval run --budget 5" />
        </div>
      )}
      {runs && runs.length > 0 && (
        <>
          <h2>Pass rate over time</h2>
          <div className="ev-sets" role="group" aria-label="Which tasks">
            <button type="button" className="chip" aria-pressed={!inSet} onClick={() => setSet(null)}>
              All <span className="ev-count">{runs.length}</span>
            </button>
            {chips.map((each) => (
              <button
                key={each.key}
                type="button"
                className="chip"
                aria-pressed={set === each.key}
                title={each.runs[0]!.tasks.join(", ")}
                onClick={() => {
                  setSet(set === each.key ? null : each.key);
                  setAllRows(false);
                }}
              >
                {setName(each.runs[0]!)} <span className="ev-count">{each.runs.length}</span>
              </button>
            ))}
            {sets.length > SETS_SHOWN && (
              <button type="button" className="ev-more-sets" aria-expanded={allSets} onClick={() => setAllSets(!allSets)}>
                {allSets ? "Fewer" : `${sets.length - chips.length} more`}
                <ChevronDown size={13} aria-hidden="true" />
              </button>
            )}
          </div>
          <History runs={runs} set={inSet ? set : null} hot={hot} onHot={setHot} picked={picked} />

          <CompareBar
            picked={picked}
            href={a && b ? `/evals/compare/?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}` : null}
            idle="Compare two runs"
            need="Tick exactly two runs in the table first"
            title={a && b ? `Compare ${a} with ${b}` : undefined}
            onClear={() => setPicked([])}
          >
            <Link
              className="button"
              href={picked.length >= 2 ? `/evals/matrix/?runs=${picked.map(encodeURIComponent).join(",")}` : "/evals/matrix/"}
            >
              {picked.length >= 2 ? `Task matrix of ${picked.length} runs` : "Task matrix"}
            </Link>
            <Link className="button" href="/evals/leaderboard/">
              Leaderboard
            </Link>
          </CompareBar>

          <div className="table-scroll ev-table">
            <table className="table" style={{ minWidth: 900 }}>
              <thead>
                <tr>
                  <th>
                    <span className="sr-only">Compare</span>
                  </th>
                  <th>Run</th>
                  <th>Passed, and its 95% range</th>
                  <th>What ran</th>
                  <th>Started</th>
                  <th className="num">Spent</th>
                  <th className="num">Model calls</th>
                  <th className="num">Seconds</th>
                </tr>
              </thead>
              <tbody onMouseLeave={() => setHot(null)}>
                {rows.map((run) => {
                  const { passed, attempts, pass_rate } = run.summary;
                  const [low, high] = passRange(passed, attempts);
                  const side = picked.indexOf(run.name);
                  return (
                    <tr
                      key={run.name}
                      data-hot={hot === run.name || undefined}
                      data-picked={side >= 0 || undefined}
                      onMouseEnter={() => setHot(run.name)}
                    >
                      <td>
                        <PickBox
                          mark={side < 0 ? "" : picked.length > 2 ? "✓" : "AB"[side]!}
                          label={`Compare ${run.name}`}
                          checked={side >= 0}
                          onChange={() => toggle(run.name)}
                        />
                      </td>
                      <td className="ev-cell-link">
                        <Link href={runLink(run.name)}>{run.name}</Link>
                        <div className="muted ev-sub">
                          {setName(run)} × {run.repeats}
                        </div>
                      </td>
                      <td className="ev-range-cell">
                        <RangeBar rate={pass_rate} low={low} high={high} />
                        <span className="ev-range-words">
                          <span>
                            <strong>{pct(pass_rate)}</strong>{" "}
                            <span className="muted">
                              {passed}/{attempts}
                            </span>
                          </span>
                          <span className="muted">
                            {pct(low)} to {pct(high)}
                          </span>
                        </span>
                      </td>
                      <td className="ev-what">
                        {run.agent} · {run.model} · {run.effort}
                        <div className="muted ev-sub">
                          config {run.config}
                          {run.executor !== "local" && ` · ${run.executor}`}
                        </div>
                      </td>
                      <td className="ev-when">{run.started_at.replace("T", " ").slice(0, 16)}</td>
                      <td className="num">{spent(run.summary.dollars)}</td>
                      <td className="num">{run.summary.mean_model_calls.toFixed(1)}</td>
                      <td className="num">{run.summary.mean_seconds.toFixed(0)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {listed.length > ROWS_SHOWN && (
            <button type="button" className="ev-more" aria-expanded={allRows} onClick={() => setAllRows(!allRows)}>
              {allRows ? "Show fewer" : `Show the other ${listed.length - ROWS_SHOWN} runs`}
              <ChevronDown size={15} aria-hidden="true" />
            </button>
          )}
        </>
      )}
    </main>
  );
}

const H = 230;
const PAD = { left: 48, right: 22, top: 18, bottom: 32 };
const DATE_ROOM = 84;

/**
 * Every run in the order it ran, one dot each. Fourteen sets of tasks can't each have a
 * colour anyone could tell apart, so there is one colour and it follows the question: point
 * at a run, or choose its set, and that set's line and ranges come forward from the rest.
 */
function History(props: {
  runs: RunListing[];
  set: string | null;
  hot: string | null;
  onHot: (name: string | null) => void;
  picked: string[];
}) {
  const { runs, hot, onHot } = props;
  const router = useRouter();
  const [ref, width] = useWidth();
  const sets = useMemo(() => bySet(runs), [runs]);
  const x = (i: number) => PAD.left + (runs.length === 1 ? 0.5 : i / (runs.length - 1)) * (width - PAD.left - PAD.right);
  const y = (rate: number) => PAD.top + (1 - rate) * (H - PAD.top - PAD.bottom);
  const index = new Map(runs.map((run, i) => [run.name, i]));
  const spot = (run: RunListing) => ({ x: x(index.get(run.name) ?? 0), y: y(run.summary.pass_rate) });

  // What can be pointed at: the chosen set's runs, or every run.
  const shown = props.set === null ? runs : (sets.find((each) => each.key === props.set)?.runs ?? []);
  const under = (event: MouseEvent<HTMLElement>) => shown[nearest(shown.map(spot), pointerIn(event, width, H), 60)];
  const at = hot === null ? -1 : runs.findIndex((run) => run.name === hot);
  const active = runs[at];
  const lit = (active && sets.find((each) => each.runs.includes(active))?.key) ?? props.set;
  const range = active && passRange(active.summary.passed, active.summary.attempts);
  const dates = labelled(runs.length, Math.max(2, Math.floor((width - PAD.left - PAD.right) / DATE_ROOM)));
  const day = (i: number) => bucketLabel(runs[i]!.started_at.slice(0, 10), "day");
  const datesShown = [...dates].sort((p, q) => p - q);

  return (
    <figure className="ev-figure">
      <div
        ref={ref}
        className="ev-plot"
        style={{ height: H, cursor: active ? "pointer" : undefined }}
        onPointerMove={(event) => onHot(under(event)?.name ?? null)}
        onPointerLeave={() => onHot(null)}
        onClick={(event) => {
          // Found again, not taken from the hover: a finger presses without hovering first.
          const run = under(event);
          if (run) router.push(runLink(run.name));
        }}
      >
        {width > 0 && (
          <svg className="ev-svg ev-history" width={width} height={H} aria-hidden="true" data-lit={lit === null ? undefined : ""}>
            {[0, 0.25, 0.5, 0.75, 1].map((rate) => (
              <g key={rate}>
                <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(rate)} y2={y(rate)} />
                <text x={PAD.left - 8} y={y(rate) + 4} textAnchor="end">
                  {pct(rate)}
                </text>
              </g>
            ))}
            {datesShown.map((i, n) =>
              // Runs are spaced by order, not by date, so a busy day says its name once.
              n > 0 && day(i) === day(datesShown[n - 1]!) ? null : (
                <text key={i} x={x(i)} y={H - 10} textAnchor={i === runs.length - 1 ? "end" : "middle"}>
                  {day(i)}
                </text>
              ),
            )}
            {sets.map(({ key, runs: list }) => {
              const line = `M${list.map((run) => `${spot(run).x},${spot(run).y}`).join("L")}`;
              return (
                <g key={key} className="ev-set" data-lit={lit === key || undefined}>
                  {lit === key &&
                    list.map((run) => {
                      const [low, high] = passRange(run.summary.passed, run.summary.attempts);
                      const { x: cx, y: cy } = spot(run);
                      return (
                        <line
                          key={run.name}
                          className="ev-band"
                          data-hot={run.name === hot || undefined}
                          x1={cx}
                          x2={cx}
                          y1={y(high)}
                          y2={y(low)}
                          style={{ transformOrigin: `${cx}px ${cy}px`, animationDelay: "0s" } as CSSProperties}
                        />
                      );
                    })}
                  {list.length > 1 && <path className="ev-line" d={line} pathLength={1} />}
                  {list.length > 1 && props.set === key && <path key={props.set} className="ev-light" d={line} pathLength={1} />}
                  {list.map((run) => (
                    <circle
                      key={run.name}
                      className="ev-run"
                      data-hot={run.name === hot || undefined}
                      data-picked={props.picked.includes(run.name) || undefined}
                      cx={spot(run).x}
                      cy={spot(run).y}
                      r={4.5}
                      style={{ "--along": (index.get(run.name) ?? 0) / runs.length } as CSSProperties}
                    />
                  ))}
                </g>
              );
            })}
          </svg>
        )}
        <Scrub
          label="Runs on the chart"
          count={shown.length}
          at={active && shown.includes(active) ? shown.indexOf(active) : null}
          onMove={(i) => onHot(i === null ? null : (shown[i]?.name ?? null))}
          describe={(i) => {
            const run = shown[i]!;
            const [low, high] = passRange(run.summary.passed, run.summary.attempts);
            return `${run.name}: ${pct(run.summary.pass_rate)}, 95% range ${pct(low)} to ${pct(high)}, ${run.model}, config ${run.config}`;
          }}
        />
        {active && range && (
          <Readout x={spot(active).x} y={spot(active).y} width={width} height={H}>
            <strong>
              {pct(active.summary.pass_rate)} <span className="muted">{active.summary.passed}/{active.summary.attempts}</span>
            </strong>
            <span>
              95% range {pct(range[0])} to {pct(range[1])}
            </span>
            <span className="muted">
              {active.name}
              <br />
              {active.model} · {active.config}
              <br />
              {setName(active)}
            </span>
            <span className="ev-tip-go">
              Press to open <ArrowRight size={12} />
            </span>
          </Readout>
        )}
      </div>
      <figcaption className="ev-key">
        <span>
          <i className="ev-key-dot" data-frontier /> One run, oldest to newest
        </span>
        <span>
          <i className="ev-key-band" /> 95% range
        </span>
      </figcaption>
    </figure>
  );
}
