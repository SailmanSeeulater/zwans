"use client";

import { ArrowDown, Check, ChevronRight, Square, X } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { SessionEnvironment, SessionStatus } from "@/lib/api";
import { plainOutput, shortDuration, type Entry, type EntryState } from "@/lib/output";
import { CopyButton } from "./Actions";
import { Rolling } from "./Impact";
import { ZMark } from "./Working";
import { Unfold, useNow } from "./inspector/Feel";

interface Props {
  status: SessionStatus | null;
  /** Null until it has been fetched; it's fetched when this tab shows and after each turn. */
  environment: SessionEnvironment | null;
  /** Why the environment couldn't be fetched, if it couldn't. */
  environmentProblem?: string | null;
  entries: Entry[];
  /** Stops a background job. Unset while the session isn't connected. */
  onStop?: (job: string) => void;
  /** Signs in to an MCP server, in a new tab. Rejects with why it couldn't. */
  onSignIn?: (server: string) => Promise<void>;
}

const MODES: Record<string, string> = { ask: "Ask before changes", auto: "Auto", "read-only": "Read-only" };

/**
 * The side pane's Activity tab: where the session runs and what it can use, then what its
 * commands and background jobs print, live.
 */
export function ActivityPanel({ status, environment, environmentProblem, entries, onStop, onSignIn }: Props) {
  return (
    <div className="inspector act-panel">
      <EnvironmentSection status={status} environment={environment} problem={environmentProblem ?? null} onSignIn={onSignIn} />
      <OutputSection entries={entries} onStop={onStop} />
    </div>
  );
}

function EnvironmentSection({
  status,
  environment: env,
  problem,
  onSignIn,
}: {
  status: SessionStatus | null;
  environment: SessionEnvironment | null;
  problem: string | null;
  onSignIn?: (server: string) => Promise<void>;
}) {
  // Folded to what matters of it, so the output, which changes, has the room.
  // A server waiting for a sign-in opens it, and it stays open once that's done.
  const [touched, setOpen] = useState<boolean | null>(null);
  const waiting = env?.mcp.some((s) => s.sign_in === "needed") ?? false;
  if (waiting && touched === null) setOpen(true);
  const open = touched ?? false;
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
        <span className="act-summary muted" data-shown={!open || undefined} aria-hidden={open || undefined}>
          {[chat ? "" : folder, env?.executor.label ?? problem].filter(Boolean).join(" · ")}
        </span>
      </button>
      <Unfold open={open}>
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
            <Fold label="MCP servers" unfolded={waiting} summary={`${started} running${started < env.mcp.length ? ` of ${env.mcp.length}` : ""}`}>
              {env.mcp.map((server) => (
                <ServerRow key={server.name} server={server} onSignIn={onSignIn} />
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
      </Unfold>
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

function ServerRow({
  server,
  onSignIn,
}: {
  server: SessionEnvironment["mcp"][number];
  onSignIn?: (server: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const needed = server.sign_in === "needed";
  const tools = server.tools.length ? server.tools.join(", ") : server.started ? "no tools" : "not started";
  const detail = needed ? (failed ?? (busy ? "Waiting for your browser…" : "Needs you to sign in")) : (server.problem ?? tools);
  return (
    <li className="env-sub">
      <span className="env-dot" data-state={needed ? "idle" : server.problem ? "failed" : server.started ? "ok" : "idle"} />
      <span className="mono">{server.name}</span>
      <span className="env-sub-detail muted" title={detail} data-wraps={failed !== null || undefined} role={needed ? "status" : undefined}>
        {server.sign_in === "signed_in" && !server.problem ? `Signed in · ${detail}` : detail}
      </span>
      {needed && onSignIn && (
        <button
          className="button button-small env-sign-in"
          aria-label={`Sign in to ${server.name}`}
          onClick={() => {
            setBusy(true);
            setFailed(null);
            onSignIn(server.name)
              .catch((error: unknown) => setFailed(error instanceof Error ? error.message : String(error)))
              .finally(() => setBusy(false));
          }}
        >
          Sign in
        </button>
      )}
    </li>
  );
}

function Fold({
  label,
  summary,
  unfolded = false,
  children,
}: {
  label: string;
  summary: string;
  /** Opens it, unless it was opened or folded by hand. */
  unfolded?: boolean;
  children: ReactNode;
}) {
  const [touched, setOpen] = useState<boolean | null>(null);
  if (unfolded && touched === null) setOpen(true);
  const open = touched ?? false;
  return (
    <li className="env-fold" data-open={open || undefined}>
      <button className="env-row env-fold-row" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="env-key muted">{label}</span>
        <span className="env-value">
          {summary}
          <ChevronRight size={12} className="changes-chevron" aria-hidden="true" />
        </span>
      </button>
      <Unfold open={open}>
        <ul className="env-fold-body">{children}</ul>
      </Unfold>
    </li>
  );
}

const ROWS = 8; // the rest fold under a line

function OutputSection({ entries, onStop }: { entries: Entry[]; onStop?: (job: string) => void }) {
  const [all, setAll] = useState(false);
  const now = useNow(entries.some((e) => e.state === "running" && e.startedAt !== null));
  const running = entries.filter((e) => e.state === "running").length;
  // What's running always shows, however many that is.
  const first = Math.max(ROWS, running);
  const later = entries.slice(first);
  const row = (entry: Entry) => <OutputRow key={entry.key} entry={entry} now={now} onStop={onStop} />;

  return (
    <section className="act-section" aria-label="Output">
      <div className="act-heading act-heading-still">
        <h2>Output</h2>
        <span className="act-running" data-shown={running > 0 || undefined}>
          {running > 0 && `${running} running`}
        </span>
      </div>
      {entries.length === 0 ? (
        <div className="act-empty muted small">
          <span className="act-empty-line mono" aria-hidden="true">
            <span className="cmd-prompt">❯</span>
            <span className="out-caret" />
          </span>
          Commands and background jobs show here as they run, with what they print.
        </div>
      ) : (
        <ul className="out-rows">{entries.slice(0, first).map(row)}</ul>
      )}
      {later.length > 0 && (
        <>
          <button className="act-heading act-more small muted" aria-expanded={all} onClick={() => setAll(!all)}>
            <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
            {later.length} earlier
          </button>
          <Unfold open={all}>
            <ul className="out-rows">{later.map(row)}</ul>
          </Unfold>
        </>
      )}
    </section>
  );
}

const LINGERS = 2_400; // ms a finished command's output stays open before it folds away

/**
 * One command or job. It's open while it runs. When it ends in front of you its line says
 * how, and what it printed stays a moment before folding; it stays for good when it failed,
 * when you're reading it, or when you opened it.
 */
function OutputRow({ entry, now, onStop }: { entry: Entry; now: number; onStop?: (job: string) => void }) {
  const running = entry.state === "running";
  const [byHand, setByHand] = useState<boolean | null>(null);
  const [was, setWas] = useState(entry.state);
  const [landed, setLanded] = useState(false);
  const [lingers, setLingers] = useState(false);
  const [stopping, setStopping] = useState(false);
  const item = useRef<HTMLLIElement>(null);
  if (entry.state !== was) {
    setWas(entry.state);
    setLanded(was === "running");
    setLingers(was === "running");
    setStopping(false);
  }
  const open = byHand ?? (running || lingers);

  const folds = lingers && entry.state !== "failed";
  useEffect(() => {
    if (!folds) return;
    const timer = setTimeout(() => {
      if (item.current?.matches(":hover, :focus-within")) setByHand((hand) => hand ?? true);
      setLingers(false);
    }, LINGERS);
    return () => clearTimeout(timer);
  }, [folds]);

  // It should be gone by now: let it be asked again.
  useEffect(() => {
    if (!stopping) return;
    const timer = setTimeout(() => setStopping(false), 8_000);
    return () => clearTimeout(timer);
  }, [stopping]);

  return (
    <li ref={item} className="out-row" data-open={open || undefined} data-state={entry.state} data-landed={landed || undefined}>
      <div className="out-line">
        <button className="out-head" aria-expanded={open} onClick={() => setByHand(!open)}>
          <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
          <OutMark key={entry.state} state={entry.state} />
          <span className="out-cmd mono" title={entry.command}>
            {entry.kind === "job" && <span className="out-job">{entry.id}</span>}
            {entry.command.split("\n")[0] || "(no command)"}
          </span>
          <span key={running ? "clock" : "end"} className="out-meta mono">
            {running && entry.startedAt !== null ? <Rolling value={meta(entry, now)} /> : meta(entry, now)}
          </span>
        </button>
        {entry.kind === "job" && running && (
          <button
            className="button button-quiet button-small out-stop"
            disabled={!onStop || stopping}
            onClick={() => {
              setStopping(true);
              onStop?.(entry.id);
            }}
            title="Stop this job and anything it started. Zwans hears of it at its next turn."
          >
            <Square size={10} aria-hidden="true" /> {stopping ? "Stopping…" : "Stop"}
          </button>
        )}
      </div>
      <Unfold open={open}>
        <OutputText text={entry.text} running={running} />
      </Unfold>
    </li>
  );
}

const STATE_WORDS = { running: "Running", ok: "Finished", failed: "Failed", stopped: "Stopped" } as const;

/** How it's going, or how it went: a shape for each, so it isn't told by colour alone. */
function OutMark({ state }: { state: EntryState }) {
  return (
    <span className="out-mark" data-state={state} role="img" aria-label={STATE_WORDS[state]} title={STATE_WORDS[state]}>
      {state === "running" && <ZMark size={12} mood="run" />}
      {state === "ok" && <Check size={12} strokeWidth={3} aria-hidden="true" />}
      {state === "failed" && <X size={12} strokeWidth={3} aria-hidden="true" />}
      {state === "stopped" && <Square size={8} fill="currentColor" aria-hidden="true" />}
    </span>
  );
}

function meta(entry: Entry, now: number): string {
  if (entry.state === "running") {
    if (entry.startedAt === null) return "running";
    // Whole seconds: a tenth that only moves once a second reads as stuck.
    return shortDuration(Math.max(0, now - entry.startedAt) / 1000).replace(/\.\ds$/, "s");
  }
  if (entry.timedOut) return "timed out";
  if (entry.state === "stopped") return "stopped";
  if (entry.exitCode !== null && (entry.exitCode !== 0 || entry.kind === "job")) return `exit ${entry.exitCode}`;
  return entry.seconds === null ? "done" : shortDuration(entry.seconds);
}

/** A command's output, with a caret at its end while more may come and each new piece lit as
 * it lands. It keeps to its end while it grows, unless the person scrolled up. */
function OutputText({ text, running }: { text: string; running: boolean }) {
  const box = useRef<HTMLPreElement>(null);
  const follow = useRef(true);
  const [away, setAway] = useState(false);
  const shown = useMemo(() => plainOutput(text), [text]);
  // How much of it was there before the latest piece. A line that was rewritten, as by a
  // progress bar, isn't a new piece.
  const [piece, setPiece] = useState({ shown, from: shown.length });
  if (piece.shown !== shown) setPiece({ shown, from: shown.startsWith(piece.shown) ? piece.shown.length : shown.length });

  // Each time, not only as text comes: a row that takes another place in the list, as when it
  // ends, is put back in the page scrolled to its top.
  useLayoutEffect(() => {
    const pre = box.current;
    if (pre && follow.current && pre.scrollTop + pre.clientHeight < pre.scrollHeight) pre.scrollTop = pre.scrollHeight;
  });

  if (!shown.trim()) {
    return (
      <p className="out-none muted small">
        {running ? "Nothing printed yet " : "It printed nothing."}
        {running && <span className="out-caret" aria-hidden="true" />}
      </p>
    );
  }
  const from = Math.min(piece.from, shown.length);
  return (
    <div className="out-box">
      <pre
        ref={box}
        className="out-text raw mono"
        tabIndex={0}
        aria-label="What it printed"
        onScroll={(event) => {
          const pre = event.currentTarget;
          follow.current = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24;
          if (away === follow.current) setAway(!follow.current);
        }}
      >
        {shown.slice(0, from)}
        {from < shown.length && (
          <span key={from} className="out-piece">
            {shown.slice(from)}
          </span>
        )}
        {running && <span className="out-caret" aria-hidden="true" />}
      </pre>
      <span className="out-copy">
        <CopyButton text={shown} label="Copy what it printed" />
      </span>
      {running && away && (
        <button
          className="out-latest"
          onClick={() => {
            const pre = box.current;
            if (pre) pre.scrollTop = pre.scrollHeight;
          }}
        >
          <ArrowDown size={11} aria-hidden="true" /> Latest
        </button>
      )}
    </div>
  );
}
