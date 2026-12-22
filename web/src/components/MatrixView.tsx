"use client";

import { ArrowRight, ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { api, type Attempt, type Report, type RunListing } from "@/lib/api";
import { dollars, pct } from "@/lib/format";
import { compareLink } from "@/lib/evalHints";
import { TokenMissing, useApi, useHasToken } from "./useApi";

const suiteKey = (r: RunListing) => `${r.model}|${r.repeats}|${[...r.tasks].sort().join(",")}`;

/** The runs to show when none are named: the latest run's suite, up to six of its runs. */
export function defaultRuns(runs: RunListing[]): string[] {
  const latest = [...runs].reverse().find((r) => r.repeats > 1) ?? runs.at(-1);
  if (!latest) return [];
  return runs.filter((r) => suiteKey(r) === suiteKey(latest)).slice(-6).map((r) => r.name);
}

function tone(passed: number, attempts: number): string {
  if (attempts === 0) return "";
  if (passed === attempts) return "cell-ok";
  return passed / attempts > 0.5 ? "cell-warn" : "cell-bad";
}

interface Shown {
  names: string[]; // the runs these reports are of, in the same order
  reports: Report[];
}

/** Tasks down the side, configs across the top, attempts passed in each cell. */
export function MatrixView() {
  const params = useSearchParams();
  const hasToken = useHasToken();
  const { data: runs, error } = useApi<RunListing[]>(hasToken ? "/api/evals" : null);
  const runsParam = params.get("runs");
  const names = useMemo(
    () => (runsParam ? runsParam.split(",").filter(Boolean) : runs ? defaultRuns(runs) : []),
    [runsParam, runs],
  );
  const [shown, setShown] = useState<Shown | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!hasToken || names.length === 0) return;
    let stale = false;
    Promise.all(names.map((n) => api<Report>(`/api/evals/${encodeURIComponent(n)}`)))
      .then((reports) => {
        if (stale) return;
        setShown({ names, reports });
        setProblem(null);
      })
      .catch((err: unknown) => {
        if (!stale) setProblem(err instanceof Error ? err.message : String(err));
      });
    return () => {
      stale = true;
    };
  }, [hasToken, names]);

  if (hasToken === false) {
    return (
      <main className="page">
        <TokenMissing />
      </main>
    );
  }
  const none = runs !== null && names.length === 0;
  return (
    <main className="page page-wide ev">
      <Link href="/evals/" className="back-link">
        <ChevronLeft size={14} aria-hidden="true" /> Eval runs
      </Link>
      <h1>Tasks × configs</h1>
      {(problem ?? (names.length === 0 ? error : null)) && <div className="notice notice-bad">{problem ?? error}</div>}
      {!shown && !problem && !error && !none && <p className="muted">Loading…</p>}
      {none && <p className="muted">No runs yet.</p>}
      {shown && <Matrix key={shown.names.join(",")} {...shown} />}
    </main>
  );
}

function Matrix({ names, reports }: Shown) {
  const [open, setOpen] = useState<{ task: string; run: number } | null>(null);
  const [over, setOver] = useState<number | null>(null); // the column under the pointer
  const tasks = [...new Set(reports.flatMap((r) => Object.keys(r.tasks)))].sort();
  const configs = reports.map((r, i) =>
    reports.filter((x) => x.config.name === r.config.name).length > 1 ? names[i]! : r.config.name,
  );
  const models = [...new Set(reports.map((r) => r.model))];
  // Runs can differ in how often they tried each task, and then "2" alone would say nothing.
  const repeats = reports.every((r) => r.repeats === reports[0]!.repeats) ? reports[0]!.repeats : null;
  const attempts = open ? reports[open.run]!.attempts.filter((a) => a.task === open.task) : [];

  return (
    <>
      <p className="muted">
        {repeats === null ? "Attempts passed out of those made" : `Attempts passed out of ${repeats}`} · {models.join(", ")} ·{" "}
        {tasks.length} tasks · {reports.length} {reports.length === 1 ? "run" : "runs"}
      </p>
      <div className="inspect-grid ev-gap">
        <section className="table-scroll ev-table">
          <table className="table matrix" onMouseLeave={() => setOver(null)}>
            <thead>
              <tr>
                <th>Task</th>
                {configs.map((c, i) => (
                  <th key={i} className="num" data-over={over === i || undefined}>
                    <Link className="ev-link" href={`/evals/run/?name=${encodeURIComponent(names[i]!)}`}>
                      {c}
                    </Link>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tasks.map((task, row) => (
                <tr key={task}>
                  <td className="mono">{task}</td>
                  {reports.map((r, i) => {
                    const s = r.tasks[task];
                    const chosen = open?.task === task && open.run === i;
                    return (
                      <td key={i} className="num" data-over={over === i || undefined} onMouseEnter={() => setOver(i)}>
                        {s && s.attempts > 0 ? (
                          <button
                            type="button"
                            className={`cell ev-cell ${tone(s.passed, s.attempts)}`}
                            style={{ "--i": row + i } as CSSProperties}
                            aria-pressed={chosen}
                            aria-label={`${task}, ${configs[i]}: ${s.passed} of ${s.attempts} passed. Show the attempts.`}
                            title={`${s.passed} of ${s.attempts} passed`}
                            onClick={() => setOpen(chosen ? null : { task, run: i })}
                          >
                            {s.attempts === repeats ? s.passed : `${s.passed}/${s.attempts}`}
                          </button>
                        ) : (
                          <span className="muted" title={s ? "Every attempt stopped early" : "Not in this run"}>
                            –
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>Passed</th>
                {reports.map((r, i) => (
                  <td key={i} className="num mono" data-over={over === i || undefined}>
                    {pct(r.summary.pass_rate)}
                  </td>
                ))}
              </tr>
              <tr>
                <th>Cost</th>
                {reports.map((r, i) => (
                  <td key={i} className="num mono" data-over={over === i || undefined}>
                    {dollars(r.summary.dollars)}
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </section>
        <aside className="panel glass inspect-side">
          {open ? (
            <div key={`${open.task} ${open.run}`} className="ev-cell-open">
              <h3>{configs[open.run]}</h3>
              <p className="mono">{open.task}</p>
              {attempts.map((attempt) => (
                <AttemptLine key={attempt.repeat} run={names[open.run]!} attempt={attempt} />
              ))}
            </div>
          ) : (
            <p className="muted small">Pick a cell to see its attempts and open their transcripts.</p>
          )}
          <h3>Key</h3>
          <div className="key-list">
            <span>
              <span className="cell cell-ok">{repeats ?? "✓"}</span> Every attempt passed
            </span>
            <span>
              <span className="cell cell-warn">·</span> Some failed, under half
            </span>
            <span>
              <span className="cell cell-bad">·</span> Half or more failed
            </span>
          </div>
          <h3 style={{ marginTop: 14 }}>What stands out</h3>
          {standouts(tasks, reports, configs).map((line) => (
            <p key={line} className="small">
              {line}
            </p>
          ))}
          {names.length === 2 && (
            <Link className="button" href={compareLink(names[0]!, names[1]!)}>
              Compare these two <ArrowRight size={14} aria-hidden="true" />
            </Link>
          )}
        </aside>
      </div>
    </>
  );
}

function AttemptLine({ run, attempt }: { run: string; attempt: Attempt }) {
  const words = (
    <>
      <i className="ev-status" data-status={attempt.status} />
      <span>
        #{attempt.repeat} {attempt.status}
      </span>
      <span className="muted">{dollars(attempt.dollars)}</span>
    </>
  );
  if (!attempt.transcript) return <span className="ev-attempt">{words}</span>;
  return (
    <Link
      className="ev-attempt"
      href={`/evals/transcript/?run=${encodeURIComponent(run)}&file=${encodeURIComponent(attempt.transcript)}`}
      title="Open its transcript"
    >
      {words}
      <ArrowRight size={13} aria-hidden="true" />
    </Link>
  );
}

/** A few plain observations: tasks that fail everywhere, and each config's worst task. A task
 * with no counted attempt in some run says nothing either way, so it's left out. */
function standouts(tasks: string[], reports: Report[], configs: string[]): string[] {
  const lines: string[] = [];
  const rate = (r: Report, t: string) => r.tasks[t]!.passed / r.tasks[t]!.attempts;
  const tried = tasks.filter((t) => reports.every((r) => (r.tasks[t]?.attempts ?? 0) > 0));
  const everywhere = tried.filter((t) => reports.every((r) => rate(r, t) < 1));
  if (everywhere.length && reports.length > 1) {
    lines.push(
      `${everywhere.join(", ")} ${everywhere.length === 1 ? "fails" : "fail"} in every config, so it's the task more than the setting.`,
    );
  }
  const solid = tried.filter((t) => reports.every((r) => rate(r, t) === 1));
  if (solid.length) lines.push(`${solid.length} of ${tasks.length} tasks pass every attempt in every config.`);
  const best = reports.reduce((b, r, i) => (r.summary.pass_rate > reports[b]!.summary.pass_rate ? i : b), 0);
  const worst = reports.reduce((w, r, i) => (r.summary.pass_rate < reports[w]!.summary.pass_rate ? i : w), 0);
  if (best !== worst) {
    // By rate, not by count: a run with more repeats passes more attempts of everything.
    const most = tried
      .map((t) => ({ t, drop: rate(reports[best]!, t) - rate(reports[worst]!, t) }))
      .sort((a, b) => b.drop - a.drop)[0];
    lines.push(
      `${configs[worst]} passes least (${pct(reports[worst]!.summary.pass_rate)})${
        most && most.drop > 0 ? `; against ${configs[best]} it loses most on ${most.t}` : ""
      }.`,
    );
  }
  lines.push("A few attempts either way is often noise: compare two runs to see the intervals.");
  return lines;
}
