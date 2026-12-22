"use client";

import { ArrowLeft, ArrowRight, ChevronDown, ChevronLeft } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo } from "react";
import type { Attempt, Report } from "@/lib/api";
import { buildTurns, type RawEvent } from "@/lib/events";
import { dollars, plural, seconds } from "@/lib/format";
import { Conversation } from "./Conversation";
import { TokenMissing, useApi, useHasToken } from "./useApi";

/** One eval attempt: how it ended, what its check said if it failed, and the conversation. */
export function TranscriptView() {
  const params = useSearchParams();
  const run = params.get("run") ?? "";
  const file = params.get("file") ?? "";
  const hasToken = useHasToken();
  const ready = hasToken && run && file;
  const { data: report } = useApi<Report>(ready ? `/api/evals/${encodeURIComponent(run)}` : null);
  const kept = report?.attempts.filter((a) => a.transcript) ?? [];
  const at = kept.findIndex((a) => a.transcript === file);
  const attempt = kept[at];

  if (hasToken === false) {
    return (
      <main className="page">
        <TokenMissing />
      </main>
    );
  }
  return (
    <main className="page ev">
      <Link href={`/evals/run/?name=${encodeURIComponent(run)}`} className="back-link">
        <ChevronLeft size={14} aria-hidden="true" /> {run || "Eval runs"}
      </Link>
      <div className="ev-title">
        <h1>{attempt ? `${attempt.task}, attempt ${attempt.repeat}` : file.replace(/\.jsonl$/, "") || "No transcript named"}</h1>
        {attempt && (
          <nav className="ev-turns" aria-label="Other attempts of this run">
            <Step run={run} to={kept[at - 1]} way="Previous" />
            <span className="muted small">
              {at + 1} of {kept.length}
            </span>
            <Step run={run} to={kept[at + 1]} way="Next" />
          </nav>
        )}
      </div>
      {attempt && (
        <p className="muted">
          <span className={`status-${attempt.status}`}>
            <i className="ev-status" data-status={attempt.status} /> {attempt.status}
          </span>{" "}
          · stopped on {attempt.stop_reason} · {dollars(attempt.dollars)} · {plural(attempt.model_calls, "model call")} ·{" "}
          {seconds(attempt.seconds)}
        </p>
      )}
      {attempt && attempt.status !== "passed" && attempt.check_output && (
        <details className="compacted ev-why">
          <summary>
            Why it failed: the check&apos;s output
            {attempt.check_exit !== null ? ` (exit code ${attempt.check_exit})` : ""}
            <ChevronDown size={14} aria-hidden="true" />
          </summary>
          <pre>{attempt.check_output}</pre>
        </details>
      )}
      {/* Its own piece, so stepping to the next attempt never shows it over this one's words. */}
      {ready && <Words key={`${run}/${file}`} path={`/api/evals/${encodeURIComponent(run)}/transcripts/${encodeURIComponent(file)}`} />}
    </main>
  );
}

function Words({ path }: { path: string }) {
  const { data: events, error } = useApi<RawEvent[]>(path);
  const turns = useMemo(() => buildTurns(events ?? []), [events]);
  return (
    <>
      {error && <div className="notice notice-bad">{error}</div>}
      {!events && !error && <p className="muted">Loading…</p>}
      {events && <Conversation turns={turns} />}
    </>
  );
}

function Step({ run, to, way }: { run: string; to?: Attempt; way: "Previous" | "Next" }) {
  const Icon = way === "Next" ? ArrowRight : ArrowLeft;
  if (!to) {
    return (
      <span className="button button-quiet icon-button" aria-hidden="true" data-none>
        <Icon size={15} />
      </span>
    );
  }
  const what = `${way}: ${to.task}, attempt ${to.repeat} (${to.status})`;
  return (
    <Link
      className="button button-quiet icon-button"
      data-way={way}
      href={`/evals/transcript/?run=${encodeURIComponent(run)}&file=${encodeURIComponent(to.transcript)}`}
      aria-label={what}
      title={what}
    >
      <Icon size={15} aria-hidden="true" />
    </Link>
  );
}
