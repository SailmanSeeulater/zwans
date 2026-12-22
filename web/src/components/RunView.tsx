"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type CSSProperties, type MouseEvent } from "react";
import type { Attempt, Report } from "@/lib/api";
import { pct, plural, spent } from "@/lib/format";
import { grouped, nearest, passRange } from "@/lib/leaderboard";
import { pointerIn, RangeBar, Readout, Scrub, useWidth } from "./LeaderboardView";
import { TokenMissing, useApi, useHasToken } from "./useApi";

// What went wrong first. The server also has "errored" (the API refused, say), which counts
// no more than "stopped" does.
const STATUSES = ["failed", "errored", "stopped", "passed"];

const transcriptLink = (run: string, attempt: Attempt) =>
  `/evals/transcript/?run=${encodeURIComponent(run)}&file=${encodeURIComponent(attempt.transcript)}`;

export function RunView() {
  const name = useSearchParams().get("name") ?? "";
  const hasToken = useHasToken();
  const { data: report, error } = useApi<Report>(hasToken && name ? `/api/evals/${encodeURIComponent(name)}` : null);

  if (hasToken === false) {
    return (
      <main className="page">
        <TokenMissing />
      </main>
    );
  }
  return (
    <main className="page page-wide ev">
      <Link href="/evals/" className="back-link">
        <ChevronLeft size={14} aria-hidden="true" /> Eval runs
      </Link>
      <h1>{name || "No run named"}</h1>
      {!name && <p className="muted">This page shows one run. Pick it from the list of runs.</p>}
      {error && <div className="notice notice-bad">{error}</div>}
      {name && !report && !error && <p className="muted">Loading…</p>}
      {report && <Run key={name} name={name} report={report} />}
    </main>
  );
}

function Run({ name, report }: { name: string; report: Report }) {
  const [only, setOnly] = useState<string | null>(null);
  const [hot, setHot] = useState<Attempt | null>(null); // the attempt under the pointer, in the strip or the table
  const { passed, attempts, pass_rate } = report.summary;
  const [low, high] = passRange(passed, attempts);
  const counts = STATUSES.map((status) => ({ status, n: report.attempts.filter((a) => a.status === status).length }));
  const left = report.attempts.length - attempts; // those that count neither way
  const rows = only ? report.attempts.filter((a) => a.status === only) : report.attempts;

  return (
    <>
      <p className="muted">
        {report.agent} · {report.model} · effort {report.effort} · config {report.config.name} · {report.executor} ·
        started {report.started_at.replace("T", " ").slice(0, 16)} · {plural(report.repeats, "attempt")} per task
        {report.out_of_budget && " · stopped when the budget ran out"}
      </p>

      <section className="panel glass ev-result">
        <div className="ev-score">
          <span className="ev-big">{pct(pass_rate)}</span>
          <span>
            {passed}/{attempts} passed
            {left > 0 && (
              <span className="muted">
                <br />
                {left} more {counts.some((c) => c.status === "errored" && c.n > 0) ? "stopped or errored" : "stopped early"}, not counted
              </span>
            )}
          </span>
        </div>
        <div className="ev-score-range">
          <RangeBar rate={pass_rate} low={low} high={high} />
          <span className="ev-range-scale muted" aria-hidden="true">
            <span>0%</span>
            <span>100%</span>
          </span>
          <span className="small">
            The true rate is most likely between <strong>{pct(low)}</strong> and <strong>{pct(high)}</strong>
          </span>
        </div>
        <dl className="ev-facts">
          <div>
            <dt>Spent</dt>
            <dd>{spent(report.summary.dollars)}</dd>
          </div>
          <div>
            <dt>Model calls per attempt</dt>
            <dd>{report.summary.mean_model_calls.toFixed(1)}</dd>
          </div>
          <div>
            <dt>Tool calls per attempt</dt>
            <dd>{report.summary.mean_tool_calls.toFixed(1)}</dd>
          </div>
        </dl>
      </section>

      <div className="row ev-heading">
        <h2>Attempts</h2>
        {counts.filter((c) => c.n > 0).length > 1 && (
          <div className="ev-sets" role="group" aria-label="Which attempts">
            <button type="button" className="chip" aria-pressed={only === null} onClick={() => setOnly(null)}>
              All <span className="ev-count">{report.attempts.length}</span>
            </button>
            {counts.map(
              ({ status, n }) =>
                n > 0 && (
                  <button key={status} type="button" className="chip" aria-pressed={only === status} onClick={() => setOnly(only === status ? null : status)}>
                    <i className="ev-status" data-status={status} /> {status} <span className="ev-count">{n}</span>
                  </button>
                ),
            )}
          </div>
        )}
      </div>
      <Strip name={name} attempts={report.attempts} only={only} hot={hot} onHot={setHot} />

      <div className="table-scroll ev-table">
        <table className="table" style={{ minWidth: 720 }}>
          <thead>
            <tr>
              <th>Task</th>
              <th>Result</th>
              <th>Stopped on</th>
              <th className="num">Spent</th>
              <th className="num">Model calls</th>
              <th className="num">Tool calls</th>
              <th className="num">Seconds</th>
            </tr>
          </thead>
          <tbody onMouseLeave={() => setHot(null)}>
            {rows.map((attempt) => (
              <tr key={`${attempt.task}-${attempt.repeat}`} data-hot={hot === attempt || undefined} onMouseEnter={() => setHot(attempt)}>
                <td className={attempt.transcript ? "ev-cell-link" : undefined}>
                  {attempt.transcript ? (
                    <Link
                      href={transcriptLink(name, attempt)}
                      aria-label={`Transcript of ${attempt.task}, attempt ${attempt.repeat}`}
                      title="Open its transcript"
                    >
                      {attempt.task} <span className="muted">#{attempt.repeat}</span>
                      <ChevronRight size={14} aria-hidden="true" className="ev-go" />
                    </Link>
                  ) : (
                    <>
                      {attempt.task} <span className="muted">#{attempt.repeat}</span>
                    </>
                  )}
                  {attempt.errors.length > 0 && <div className="muted ev-sub ev-clamp">{attempt.errors[0]}</div>}
                </td>
                <td className={`ev-state status-${attempt.status}`}>
                  <i className="ev-status" data-status={attempt.status} /> {attempt.status}
                </td>
                <td className="muted">{attempt.stop_reason}</td>
                <td className="num">${attempt.dollars.toFixed(4)}</td>
                <td className="num">{attempt.model_calls}</td>
                <td className="num">{attempt.tool_calls}</td>
                <td className="num">{attempt.seconds.toFixed(0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

const STRIP_H = 52;
const EDGE = 8; // between the strip's ends and its first and last strokes

/** The whole run at a glance: a stroke for each attempt, a task's attempts side by side. One
 * that failed stands tall and one that passed stays low, so trouble shows without colour. */
function Strip(props: { name: string; attempts: Attempt[]; only: string | null; hot: Attempt | null; onHot: (a: Attempt | null) => void }) {
  const { attempts, hot, onHot } = props;
  const router = useRouter();
  const [ref, width] = useWidth();
  const places = grouped(attempts);
  const step = (width - 2 * EDGE) / ((places.at(-1) ?? 0) + 1);
  const x = (i: number) => EDGE + ((places[i] ?? 0) + 0.5) * step;
  const under = (event: MouseEvent<HTMLElement>) => {
    const strokes = attempts.map((_, i) => ({ x: x(i), y: 0 }));
    return attempts[nearest(strokes, { x: pointerIn(event, width, STRIP_H).x, y: 0 })];
  };
  const at = hot ? attempts.indexOf(hot) : -1;
  const describe = (a: Attempt) => `${a.task}, attempt ${a.repeat}: ${a.status}, stopped on ${a.stop_reason}`;

  return (
    <div
      ref={ref}
      className="ev-plot ev-strip"
      style={{ height: STRIP_H, cursor: hot?.transcript ? "pointer" : undefined }}
      onPointerMove={(event) => onHot(under(event) ?? null)}
      onPointerLeave={() => onHot(null)}
      onClick={(event) => {
        // Found again, not taken from the hover: a finger presses without hovering first.
        const attempt = under(event);
        if (attempt?.transcript) router.push(transcriptLink(props.name, attempt));
      }}
    >
      {width > 0 &&
        attempts.map((attempt, i) => (
          <span
            key={i}
            className="ev-stroke"
            aria-hidden="true"
            data-status={attempt.status}
            data-hot={hot === attempt || undefined}
            data-out={(props.only !== null && props.only !== attempt.status) || undefined}
            style={{ left: x(i), width: Math.max(2, Math.min(12, step - 2)), "--along": i / attempts.length } as CSSProperties}
          />
        ))}
      <Scrub label="Attempts" count={attempts.length} at={at < 0 ? null : at} describe={(i) => describe(attempts[i]!)} onMove={(i) => onHot(i === null ? null : (attempts[i] ?? null))} />
      {hot && at >= 0 && (
        <Readout x={x(at)} y={STRIP_H / 2 - 6} width={width} height={STRIP_H}>
          <strong className={`status-${hot.status}`}>{hot.status}</strong>
          <span>
            {hot.task} #{hot.repeat}
          </span>
          <span className="muted">
            {plural(hot.model_calls, "model call")} · {hot.seconds.toFixed(0)} s · ${hot.dollars.toFixed(4)}
          </span>
        </Readout>
      )}
    </div>
  );
}
