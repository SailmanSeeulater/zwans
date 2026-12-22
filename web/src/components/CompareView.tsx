"use client";

import { ArrowDown, ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { api, type Attempt, type Comparison, type Difference, type Report } from "@/lib/api";
import { align, firstDivergence, toSteps, type Row, type Step } from "@/lib/align";
import type { RawEvent } from "@/lib/events";
import { Fold } from "./LeaderboardView";
import { TokenMissing, useApi, useHasToken } from "./useApi";

const pct = (x: number) => `${Math.round(x * 100)}%`;

function formatMetric(metric: string, value: number, signed = false): string {
  const [scale, digits, unit] =
    metric === "pass rate" ? [100, 0, signed ? " pts" : "%"] : metric === "dollars" ? [1, 4, ""] : [1, 1, ""];
  const text = Math.abs(value * scale).toFixed(digits);
  // No sign on what rounds to nothing: "-0.0" reads as a drop.
  const sign = Number(text) === 0 ? "" : value < 0 ? "−" : signed ? "+" : "";
  return `${sign}${metric === "dollars" ? "$" : ""}${text}${unit}`;
}

/** Whether the person asked for less motion, in the system or in Settings. */
function lessMotion(): boolean {
  const { motion } = document.documentElement.dataset;
  return motion === "reduced" || (motion !== "full" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}
const scrolling = (): ScrollBehavior => (lessMotion() ? "auto" : "smooth");

export function CompareView() {
  const params = useSearchParams();
  const a = params.get("a") ?? "";
  const b = params.get("b") ?? "";
  const hasToken = useHasToken();
  const ready = hasToken && a && b;
  const { data: comparison, error } = useApi<Comparison>(
    ready ? `/api/evals/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}` : null,
  );
  const { data: reportA } = useApi<Report>(ready ? `/api/evals/${encodeURIComponent(a)}` : null);
  const { data: reportB } = useApi<Report>(ready ? `/api/evals/${encodeURIComponent(b)}` : null);
  const [task, setTask] = useState<string | null>(null);

  const changed = useMemo(() => {
    if (!comparison) return [];
    return Object.entries(comparison.task_pass_rates)
      .filter(([, [before, after]]) => before !== after)
      .sort(([, x], [, y]) => x[1] - x[0] - (y[1] - y[0]));
  }, [comparison]);

  if (hasToken === false) {
    return (
      <main className="page">
        <TokenMissing />
      </main>
    );
  }
  // Two runs of one config are told apart by the runs' names, not "default against default".
  const sameConfig = reportA && reportB && reportA.config.name === reportB.config.name;
  const nameA = sameConfig ? a : (reportA?.config.name ?? a);
  const nameB = sameConfig ? b : (reportB?.config.name ?? b);
  const models = [...new Set([reportA?.model, reportB?.model].filter(Boolean))].join(" → ");
  const metric = (name: string) => comparison?.differences.find((d) => d.metric === name);

  return (
    <main className="page page-wide ev">
      <Link href="/evals/" className="back-link">
        <ChevronLeft size={14} aria-hidden="true" /> Eval runs
      </Link>
      {a && b ? (
        <h1 className="ev-versus">
          <span>
            <i className="dot-key dot-a" aria-hidden="true" />
            {"\u00a0"}
            {nameA}
          </span>{" "}
          <span className="muted">against</span>{" "}
          <span>
            <i className="dot-key dot-b" aria-hidden="true" />
            {"\u00a0"}
            {nameB}
          </span>
        </h1>
      ) : (
        <>
          <h1>Compare two runs</h1>
          <p className="muted">Tick two in the list of runs, and they open here side by side.</p>
        </>
      )}
      {reportA && reportB && (
        <p className="muted">
          {sameConfig ? `config ${reportA.config.name}` : `${a} → ${b}`} · {models} · {comparison?.tasks.length ?? "…"} tasks ·{" "}
          {reportA.repeats === reportB.repeats ? reportA.repeats : `${reportA.repeats} and ${reportB.repeats}`} attempts each
        </p>
      )}
      {error && <div className="notice notice-bad">{error}</div>}
      {a && b && !error && !(comparison && reportA && reportB) && <p className="muted">Loading…</p>}
      {comparison && reportA && reportB && (
        <>
          <div className="kpis">
            <Kpi label="Pass rate" a={pct(reportA.summary.pass_rate)} b={pct(reportB.summary.pass_rate)} d={metric("pass rate")} />
            <Kpi label="Cost of the run" a={`$${reportA.summary.dollars.toFixed(2)}`} b={`$${reportB.summary.dollars.toFixed(2)}`} d={metric("dollars")} />
            <Kpi label="Seconds per task" a={reportA.summary.mean_seconds.toFixed(0)} b={reportB.summary.mean_seconds.toFixed(0)} d={metric("seconds")} />
            <Kpi label="Model calls per task" a={reportA.summary.mean_model_calls.toFixed(1)} b={reportB.summary.mean_model_calls.toFixed(1)} d={metric("model calls")} />
          </div>

          <div className="inspect-grid">
            <section className="panel glass">
              <h2 style={{ marginTop: 0 }}>Attempts passed, per task</h2>
              <TaskDots rates={comparison.task_pass_rates} a={reportA} b={reportB} nameA={nameA} nameB={nameB} task={task} onPick={setTask} />
            </section>
            <aside className="panel glass inspect-side">
              <h3>Reading it</h3>
              {reading(comparison, reportA, reportB, nameA, nameB).map((line) => (
                <p key={line} className="small">
                  {line}
                </p>
              ))}
            </aside>
          </div>

          <div className="ev-gap" />
          <Fold title="Every metric" note="with 95% intervals">
            <p>
              B minus A, each with a 95% interval from a paired bootstrap over tasks. Significant means the interval
              leaves out zero.
            </p>
            <div className="table-scroll ev-table">
            <table className="table" style={{ minWidth: 620 }}>
              <thead>
                <tr>
                  <th>Metric, per task</th>
                  <th className="num">A</th>
                  <th className="num">B</th>
                  <th className="num">B − A</th>
                  <th className="ev-delta-head">95% interval, around no change</th>
                  <th>
                    <span className="sr-only">Verdict</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {comparison.differences.map((d) => (
                  <tr key={d.metric} className={d.significant ? "significant" : ""}>
                    <td>{d.metric}</td>
                    <td className="num">{formatMetric(d.metric, d.a)}</td>
                    <td className="num">{formatMetric(d.metric, d.b)}</td>
                    <td className="num">{formatMetric(d.metric, d.delta, true)}</td>
                    <td>
                      <DeltaBar d={d} />
                      <span className="ev-delta-words">
                        {formatMetric(d.metric, d.low, true)} to {formatMetric(d.metric, d.high, true)}
                      </span>
                    </td>
                    <td className={d.significant ? "" : "muted"}>{d.significant ? "significant" : "within noise"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
            <p style={{ marginTop: 10 }}>
              {comparison.tasks.length} tasks in both
              {comparison.only_in_a.length > 0 && ` · only in A: ${comparison.only_in_a.join(", ")}`}
              {comparison.only_in_b.length > 0 && ` · only in B: ${comparison.only_in_b.join(", ")}`}
            </p>
          </Fold>

          <h2>Step by step</h2>
          <p className="muted">
            Pick a task to line up one attempt from each run and find where they part ways.{" "}
            <select className="select" value={task ?? ""} onChange={(e) => setTask(e.target.value || null)} aria-label="Task">
              <option value="">Choose a task…</option>
              {changed.length > 0 && (
                <optgroup label="Pass rate changed">
                  {changed.map(([name]) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </optgroup>
              )}
              <optgroup label="All tasks">
                {comparison.tasks.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </optgroup>
            </select>
          </p>
          {task && (
            <TaskDiff
              key={task}
              task={task}
              a={a}
              b={b}
              attemptsA={reportA.attempts}
              attemptsB={reportB.attempts}
              better={(comparison.task_pass_rates[task]?.[1] ?? 0) > (comparison.task_pass_rates[task]?.[0] ?? 0)}
            />
          )}
        </>
      )}
    </main>
  );
}

function Kpi({ label, a, b, d }: { label: string; a: string; b: string; d?: Difference }) {
  return (
    <div className="panel glass" data-significant={d?.significant || undefined}>
      <span className="stat-label">{label}</span>
      <span className="kpi-change">
        <span className="muted">{a}</span> → <span className="stat-value">{b}</span>
      </span>
      {d && (
        <>
          <DeltaBar d={d} />
          <span className={`small ${d.significant ? "significant" : "muted"}`}>
            {formatMetric(d.metric, d.delta, true)} per task · {d.significant ? "significant" : "within noise"}
          </span>
          <span className="small muted">
            95%: {formatMetric(d.metric, d.low, true)} to {formatMetric(d.metric, d.high, true)}
          </span>
        </>
      )}
    </div>
  );
}

/** A difference's 95% interval, with no change always in the middle. A band that takes in the
 * middle can't rule out no change, which is what "within noise" means, seen at a glance. */
function DeltaBar({ d }: { d: Difference }) {
  const far = Math.max(Math.abs(d.low), Math.abs(d.high), Math.abs(d.delta)) * 1.15 || 1;
  const at = (x: number) => `${50 + (x / far) * 50}%`;
  return (
    <span
      className="ev-range ev-delta"
      aria-hidden="true"
      data-significant={d.significant || undefined}
      style={{ "--low": at(d.low), "--high": at(d.high), "--rate": at(d.delta) } as CSSProperties}
    >
      <span className="ev-range-band" />
      <span className="ev-range-rate" />
    </span>
  );
}

/** Each task's passes in A and B on one scale, joined by a line. Tasks that moved come first,
 * the biggest loss at the top; those that passed as often in both fold away. */
function TaskDots(props: {
  rates: Record<string, [number, number]>;
  a: Report;
  b: Report;
  nameA: string;
  nameB: string;
  task: string | null;
  onPick: (task: string) => void;
}) {
  const rows = Object.entries(props.rates).sort(([x], [y]) => x.localeCompare(y));
  const moved = rows.filter(([, [ra, rb]]) => ra !== rb).sort(([, x], [, y]) => x[1] - x[0] - (y[1] - y[0]));
  const level = rows.filter(([, [ra, rb]]) => ra === rb);
  const count = (report: Report, task: string) => `${report.tasks[task]?.passed ?? 0} of ${report.tasks[task]?.attempts ?? 0}`;
  // The scale counts attempts only when every task really had the same number in both runs.
  const { repeats } = props.a;
  const even = props.b.repeats === repeats && rows.every(([t]) => props.a.tasks[t]?.attempts === repeats && props.b.tasks[t]?.attempts === repeats);
  const at = (rate: number) => `${rate * 100}%`;

  const line = ([task, [ra, rb]]: (typeof rows)[number], i: number) => {
    const words = `${count(props.a, task)} → ${count(props.b, task)}`;
    return (
      <button
        key={task}
        type="button"
        className="dots-row"
        aria-pressed={props.task === task}
        onClick={() => props.onPick(task)}
        title={`${task}: ${words}. Line up the two transcripts.`}
        style={{ "--i": i, "--from": at(ra) } as CSSProperties}
      >
        <span className="mono small dots-name">{task}</span>
        <span className="dots-track">
          {ra !== rb && (
            <span
              className={`dots-line ${rb < ra ? "dots-worse" : "dots-better"}`}
              style={{ left: at(Math.min(ra, rb)), width: at(Math.abs(rb - ra)), transformOrigin: rb < ra ? "100% 50%" : "0 50%" }}
            />
          )}
          <span className="dot dot-a" style={{ left: at(ra) }} />
          <span className="dot dot-b" style={{ left: at(rb) }} />
        </span>
        <span className="ev-dots-words">{words}</span>
      </button>
    );
  };

  return (
    <div className="dots">
      <div className="dots-row dots-axis" aria-hidden="true">
        <span />
        <span className="dots-track">
          <span style={{ left: "0%" }}>{even ? 0 : "0%"}</span>
          <span style={{ left: "50%" }}>{even ? repeats / 2 : "50%"}</span>
          <span style={{ left: "100%" }}>{even ? repeats : "100%"}</span>
        </span>
        <span />
      </div>
      {moved.map(line)}
      {level.length > 0 && (
        <Fold
          title={`${level.length} ${level.length === 1 ? "task" : "tasks"} passed as often in both`}
          note={level.every(([, [ra]]) => ra === 1) ? "every attempt" : undefined}
        >
          {level.map(line)}
        </Fold>
      )}
      <div className="row small muted" style={{ marginTop: 8 }}>
        <span>
          <span className="dot-key dot-a" /> {props.nameA}
        </span>
        <span>
          <span className="dot-key dot-b" /> {props.nameB}
        </span>
      </div>
    </div>
  );
}

/** A plain reading of the comparison, from its own numbers. */
function reading(c: Comparison, ra: Report, rb: Report, nameA: string, nameB: string): string[] {
  const lines: string[] = [];
  // A run that made more attempts costs more in all, so those are compared by the attempt.
  const even = ra.summary.attempts === rb.summary.attempts;
  const [costA, costB] = even ? [ra.summary.dollars, rb.summary.dollars] : [ra.summary.mean_dollars, rb.summary.mean_dollars];
  const costRatio = costB / (costA || 1);
  const cost = c.differences.find((d) => d.metric === "dollars");
  if (costA === 0 || costB === 0) {
    // A model on this machine is free, and nothing is a percentage of that.
    const [free, paid] = costA === 0 ? [nameA, nameB] : [nameB, nameA];
    lines.push(costA === costB ? "Neither cost anything." : `${free} cost nothing, and ${paid} $${Math.max(costA, costB).toFixed(2)}${even ? "" : " per attempt"}.`);
  } else if (costRatio > 1.15 || costRatio < 0.87) {
    lines.push(
      `${nameB} cost ${costRatio > 1 ? `${costRatio.toFixed(1)}× as much as` : `${Math.round((1 - costRatio) * 100)}% less than`} ${nameA}${even ? "" : " per attempt"}${cost?.significant ? ", a real difference" : ", though within noise"}.`,
    );
  } else {
    lines.push(`The two cost about the same${even ? "" : " per attempt"}.`);
  }
  const passDelta = rb.summary.passed - ra.summary.passed;
  const moved = Object.entries(c.task_pass_rates).filter(([, [x, y]]) => x !== y);
  const pass = c.differences.find((d) => d.metric === "pass rate");
  if (moved.length === 0) {
    lines.push("Every task passed exactly as often in both.");
  } else {
    const change = even
      ? `${Math.abs(passDelta)} ${Math.abs(passDelta) === 1 ? "attempt" : "attempts"} ${passDelta >= 0 ? "more" : "fewer"} passed, out of ${ra.summary.attempts}`
      : `${nameB} passed ${rb.summary.passed} of ${rb.summary.attempts} and ${nameA} ${ra.summary.passed} of ${ra.summary.attempts}`;
    lines.push(
      `${change}, spread over ${moved.length} ${moved.length === 1 ? "task" : "tasks"}. ${pass?.significant ? "That is outside the noise." : "That is within the noise: tasks that flip between runs can do this on their own."}`,
    );
  }
  if (!pass?.significant && moved.length > 0) {
    lines.push(`To be sure, rerun ${moved.map(([t]) => t).join(", ")} with more repeats.`);
  }
  return lines;
}

/** The attempt to show by default: the one that ended as asked, or the first there is. */
function pick(attempts: Attempt[], prefer: Attempt["status"]): Attempt | undefined {
  return attempts.find((x) => x.status === prefer) ?? attempts[0];
}

function TaskDiff(props: { task: string; a: string; b: string; attemptsA: Attempt[]; attemptsB: Attempt[]; better: boolean }) {
  const inA = props.attemptsA.filter((x) => x.task === props.task && x.transcript);
  const inB = props.attemptsB.filter((x) => x.task === props.task && x.transcript);
  // What to line up first is a pass against a failure, whichever side has which.
  const [fileA, setFileA] = useState(pick(inA, props.better ? "failed" : "passed")?.transcript ?? "");
  const [fileB, setFileB] = useState(pick(inB, props.better ? "passed" : "failed")?.transcript ?? "");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const first = useRef<HTMLDivElement | null>(null);
  const section = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!fileA || !fileB) return;
    const load = (run: string, file: string) =>
      api<RawEvent[]>(`/api/evals/${encodeURIComponent(run)}/transcripts/${encodeURIComponent(file)}`);
    let stale = false;
    Promise.all([load(props.a, fileA), load(props.b, fileB)])
      .then(([eventsA, eventsB]) => {
        if (stale) return;
        setRows(align(toSteps(eventsA), toSteps(eventsB)));
        setProblem(null);
      })
      .catch((err: unknown) => {
        if (!stale) setProblem(err instanceof Error ? err.message : String(err));
      });
    return () => {
      stale = true;
    };
  }, [props.a, props.b, fileA, fileB]);

  const divergence = rows ? firstDivergence(rows) : -1;
  useEffect(() => {
    if (first.current) first.current.scrollIntoView({ block: "center", behavior: scrolling() });
    else section.current?.scrollIntoView({ block: "start", behavior: scrolling() });
  }, [rows]);

  const chooser = (attempts: Attempt[], value: string, set: (v: string) => void, label: string) => (
    <select className="select" value={value} onChange={(e) => set(e.target.value)} aria-label={label}>
      {attempts.map((x) => (
        <option key={x.transcript} value={x.transcript}>
          #{x.repeat} {x.status}
        </option>
      ))}
    </select>
  );

  return (
    <section ref={section}>
      <h2>{props.task}: the two transcripts, step by step</h2>
      <div className="row" style={{ marginBottom: 10 }}>
        A {chooser(inA, fileA, setFileA, "Attempt in A")} B {chooser(inB, fileB, setFileB, "Attempt in B")}
        {rows && divergence === -1 && <span className="muted">The two runs took the same steps.</span>}
        {rows && divergence >= 0 && (
          <button
            type="button"
            className="chip ev-parted"
            onClick={() => first.current?.scrollIntoView({ block: "center", behavior: scrolling() })}
          >
            They first part ways at step {divergence + 1} <ArrowDown size={12} aria-hidden="true" />
          </button>
        )}
      </div>
      {(!fileA || !fileB) && (
        <p className="muted">
          There&apos;s no transcript of this task in {fileA ? props.b : fileB ? props.a : "either run"}, so nothing to line up.
        </p>
      )}
      {fileA && fileB && !rows && !problem && <p className="muted">Loading…</p>}
      {problem && <div className="notice notice-bad">{problem}</div>}
      {rows && (
        <div className="steps">
          <div className="label">#</div>
          <div className="label">{props.a}</div>
          <div className="label">{props.b}</div>
          {rows.map((row, i) => {
            const style = i === divergence ? "step-first" : row.same ? "" : "step-differs";
            return (
              <div key={i} style={{ display: "contents" }}>
                <div className={`step-index ${style}`} ref={i === divergence ? first : undefined}>
                  {i + 1}
                </div>
                <StepCell step={row.a} className={style} />
                <StepCell step={row.b} className={style} />
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function StepCell({ step, className }: { step: Step | null; className: string }) {
  if (!step) return <div className={`step step-gap ${className}`}>·</div>;
  return (
    <div className={`step ${step.isError ? "step-error" : ""} ${className}`}>
      <details>
        <summary>{step.kind === "text" ? `“${step.label}”` : step.label}</summary>
        <pre className="raw">{step.detail}</pre>
      </details>
    </div>
  );
}
