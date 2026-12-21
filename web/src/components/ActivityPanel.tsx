"use client";

import { ChevronRight, Square } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { SessionEnvironment, SessionStatus } from "@/lib/api";
import { plainOutput, shortDuration, type Entry } from "@/lib/output";

interface Props {
  status: SessionStatus | null;
  /** Null until it has been fetched; it's fetched when this tab shows and after each turn. */
  environment: SessionEnvironment | null;
  /** Why the environment couldn't be fetched, if it couldn't. */
  environmentProblem?: string | null;
  entries: Entry[];
  /** Stops a background job. Unset while the session isn't connected. */
  onStop?: (job: string) => void;
}

const MODES: Record<string, string> = { ask: "Ask before changes", auto: "Auto", "read-only": "Read-only" };

/**
 * The side pane's Activity tab: where the session runs and what it can use, then what its
 * commands and background jobs print, live.
 */
export function ActivityPanel({ status, environment, environmentProblem, entries, onStop }: Props) {
  return (
    <div className="inspector act-panel">
      <EnvironmentSection status={status} environment={environment} problem={environmentProblem ?? null} />
      <OutputSection entries={entries} onStop={onStop} />
    </div>
  );
}

function EnvironmentSection({
  status,
  environment: env,
  problem,
}: {
  status: SessionStatus | null;
  environment: SessionEnvironment | null;
  problem: string | null;
}) {
  const [open, setOpen] = useState(true);
  const folder = (env?.workspace ?? status?.workspace ?? "").split("/").filter(Boolean).at(-1) ?? "";
  const chat = env?.chat ?? status?.chat ?? false;
  const model = status?.model ?? env?.model ?? "";
  const mode = status?.planning ? "Plan" : (MODES[status?.mode ?? env?.mode ?? ""] ?? status?.mode ?? env?.mode ?? "");
  const started = env?.mcp.filter((s) => s.started).length ?? 0;

  return (
    <section className="act-section" aria-label="Environment">
      <button className="act-heading" aria-expanded={open} onClick={() => setOpen(!open)}>
        <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
        <h2>Environment</h2>
        {!open && env && <span className="act-summary muted">{env.executor.label}</span>}
      </button>
      {open && (
        <ul className="env-rows">
          {!chat && (
            <Row label="Folder" title={env?.workspace ?? status?.workspace}>
              <span className="mono">{folder}</span>
              {env?.git?.branch && <span className="muted"> on </span>}
              {env?.git?.branch && <span className="mono">{env.git.branch}</span>}
            </Row>
          )}
          <Row label="Runs on" title={env?.executor.label}>
            {env ? env.executor.label : <span className="muted">{problem ?? "Looking…"}</span>}
          </Row>
          <Row label="Model" title={model}>
            <span className="mono">{status?.demo ? "Scripted model" : model}</span>
            {(status?.local ?? env?.local) && <span className="muted"> · on this machine</span>}
          </Row>
          {!chat && <Row label="Mode">{mode}</Row>}
          {env && env.mcp.length > 0 && (
            <Fold label="MCP servers" summary={`${started} running${started < env.mcp.length ? ` of ${env.mcp.length}` : ""}`}>
              {env.mcp.map((server) => (
                <li key={server.name} className="env-sub">
                  <span className="env-dot" data-state={server.problem ? "failed" : server.started ? "ok" : "idle"} />
                  <span className="mono">{server.name}</span>
                  <span className="env-sub-detail muted" title={server.problem ?? server.tools.join(", ")}>
                    {server.problem ?? (server.tools.length ? server.tools.join(", ") : server.started ? "no tools" : "not started")}
                  </span>
                </li>
              ))}
            </Fold>
          )}
          {env && env.tools.length > 0 && (
            <Fold label="Tools" summary={`${env.tools.length} tools`}>
              <li className="env-tools">
                {env.tools.map((tool) => (
                  <span
                    key={tool.name}
                    className="env-tool mono"
                    data-deferred={tool.deferred || undefined}
                    title={tool.deferred ? "Loaded when the model asks for it" : undefined}
                  >
                    {tool.name}
                  </span>
                ))}
                {env.tools.some((t) => t.deferred) && (
                  <span className="muted small env-tools-note">Faded ones load when the model asks for them.</span>
                )}
              </li>
            </Fold>
          )}
        </ul>
      )}
    </section>
  );
}

function Row({ label, title, children }: { label: string; title?: string; children: ReactNode }) {
  return (
    <li className="env-row">
      <span className="env-key muted">{label}</span>
      <span className="env-value" title={title}>
        {children}
      </span>
    </li>
  );
}

function Fold({ label, summary, children }: { label: string; summary: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="env-fold" data-open={open || undefined}>
      <button className="env-row env-fold-row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="env-key muted">{label}</span>
        <span className="env-value">
          {summary}
          <ChevronRight size={12} className="changes-chevron" aria-hidden="true" />
        </span>
      </button>
      {open && <ul className="env-fold-body">{children}</ul>}
    </li>
  );
}

function OutputSection({ entries, onStop }: { entries: Entry[]; onStop?: (job: string) => void }) {
  // Whether each row was opened or closed by hand; otherwise a running one shows its output.
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const anyRunning = entries.some((e) => e.state === "running" && e.startedAt !== null);
  const now = useNow(anyRunning);

  return (
    <section className="act-section" aria-label="Output">
      <div className="act-heading act-heading-still">
        <h2>Output</h2>
      </div>
      {entries.length === 0 ? (
        <p className="muted small act-empty">Nothing has run yet. Commands and background jobs show here as they run.</p>
      ) : (
        <ul className="out-rows">
          {entries.map((entry) => {
            const open = toggled[entry.key] ?? entry.state === "running";
            return (
              <li key={entry.key} className="out-row" data-open={open || undefined} data-state={entry.state}>
                <div className="out-line">
                  <button
                    className="out-head"
                    aria-expanded={open}
                    onClick={() => setToggled((was) => ({ ...was, [entry.key]: !open }))}
                  >
                    <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
                    <span className="out-dot" data-state={entry.state} aria-label={STATE_WORDS[entry.state]} />
                    <span className="out-cmd mono" title={entry.command}>
                      {entry.kind === "job" && <span className="out-job">{entry.id}</span>}
                      {entry.command.split("\n")[0] || "(no command)"}
                    </span>
                    <span className="out-meta mono">{meta(entry, now)}</span>
                  </button>
                  {entry.kind === "job" && entry.state === "running" && (
                    <button
                      className="button button-quiet button-small out-stop"
                      disabled={!onStop}
                      onClick={() => onStop?.(entry.id)}
                      title="Stop this job and anything it started. Zwans hears of it at its next turn."
                    >
                      <Square size={10} aria-hidden="true" /> Stop
                    </button>
                  )}
                </div>
                {open && <OutputText text={entry.text} running={entry.state === "running"} />}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

const STATE_WORDS = { running: "Running", ok: "Finished", failed: "Failed", stopped: "Stopped" } as const;

function meta(entry: Entry, now: number): string {
  if (entry.state === "running") {
    return entry.startedAt === null ? "running" : shortDuration(Math.max(0, now - entry.startedAt) / 1000);
  }
  if (entry.timedOut) return "timed out";
  if (entry.state === "stopped") return "stopped";
  if (entry.exitCode !== null && (entry.exitCode !== 0 || entry.kind === "job")) return `exit ${entry.exitCode}`;
  return entry.seconds === null ? "done" : shortDuration(entry.seconds);
}

/** The time now, ticking once a second while `ticking`, for the running rows' clocks. */
function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!ticking) return;
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 1_000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [ticking]);
  return now;
}

/** A command's output. It keeps to its end while it grows, unless the person scrolled up. */
function OutputText({ text, running }: { text: string; running: boolean }) {
  const box = useRef<HTMLPreElement>(null);
  const follow = useRef(true);
  const shown = useMemo(() => plainOutput(text), [text]);

  useLayoutEffect(() => {
    const pre = box.current;
    if (pre && follow.current) pre.scrollTop = pre.scrollHeight;
  }, [shown]);

  if (!shown.trim()) {
    return <p className="out-none muted small">{running ? "Nothing printed yet." : "It printed nothing."}</p>;
  }
  return (
    <pre
      ref={box}
      className="out-text raw mono"
      tabIndex={0}
      onScroll={(event) => {
        const pre = event.currentTarget;
        follow.current = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
      }}
    >
      {shown}
    </pre>
  );
}
