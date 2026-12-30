"use client";

import { Check, ChevronRight, ExternalLink, Eye, GitBranch, GitPullRequest, Loader2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type GitInfo, type OwnedChange, type Shipped } from "@/lib/api";
import { CommandLine } from "./CommandLine";
import { Arrived, Burst } from "./Impact";
import { Ticks } from "./Ticks";

interface Props {
  sessionId: string;
  /** False while a turn runs: its work isn't finished. */
  ready: boolean;
  onClose: () => void;
}

/**
 * Shipping a session's work: a branch, a commit of the files ticked here, a push, and a pull
 * request through GitHub's gh. Files only the agent changed are ticked to begin with; ones
 * with the person's own changes are theirs to add. The branch, title and body start from the
 * session and are edited here; nothing happens until the button is pressed.
 */
export function ShipBox({ sessionId, ready, onClose }: Props) {
  const [info, setInfo] = useState<GitInfo | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [branch, setBranch] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [push, setPush] = useState(true);
  const [pr, setPr] = useState(true);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Shipped | null>(null);

  useEffect(() => {
    let current = true;
    api<GitInfo>(`/api/sessions/${encodeURIComponent(sessionId)}/git`)
      .then((found) => {
        if (!current) return;
        setInfo(found);
        setChosen(new Set(found.files?.filter((f) => f.whose === "agent").map((f) => f.path)));
        if (found.draft) {
          setBranch(found.draft.branch);
          setTitle(found.draft.title);
          setBody(found.draft.body);
        }
        const state = found.state;
        setPush(Boolean(state.remote));
        setPr(Boolean(state.remote && state.github && state.gh));
      })
      .catch((error: unknown) => current && setProblem(error instanceof Error ? error.message : String(error)));
    return () => {
      current = false;
    };
  }, [sessionId]);

  const ship = async () => {
    setBusy(true);
    setProblem(null);
    try {
      setDone(
        await api<Shipped>(`/api/sessions/${encodeURIComponent(sessionId)}/ship`, {
          method: "POST",
          body: JSON.stringify({
            branch,
            title,
            body,
            push,
            pull_request: push && pr,
            files: [...chosen],
            seen: info?.seen ?? "",
          }),
        }),
      );
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const opened = done?.url;
  useEffect(() => {
    // Now that there's a pull request, what following it would do.
    if (!opened) return;
    let current = true;
    api<GitInfo>(`/api/sessions/${encodeURIComponent(sessionId)}/git`)
      .then((found) => current && setInfo(found))
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [opened, sessionId]);

  const follow = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const number = Number(info?.pr?.url.split("/").pop());
      await api(`/api/sessions/${encodeURIComponent(sessionId)}/follow`, {
        method: "POST",
        body: JSON.stringify({ number }),
      });
      onClose();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const followIt = info?.pr && (
    <div className="ship-follow">
      <button className="button" onClick={() => void follow()} disabled={busy} type="button">
        <Eye size={13} aria-hidden="true" /> Follow {done ? "it" : `#${info.pr.url.split("/").pop()}`}
      </button>
      <p className="muted small"><Ticks text={info.pr.consent} /></p>
    </div>
  );

  const state = info?.state;
  const files = info?.files ?? [];
  const canPr = Boolean(state?.remote && state.github && state.gh);
  const label = !push ? "Commit" : pr && canPr ? "Commit, push and open PR" : "Commit and push";

  return (
    <section className="ship" aria-label="Ship these changes" data-busy={busy || undefined} data-done={done ? "" : undefined}>
      <header className="ship-head">
        <span className="burst-from">
          <GitPullRequest size={15} aria-hidden="true" />
          {done && done.steps.every((step) => step.ok) && (
            <Arrived.Provider value>
              <Burst />
            </Arrived.Provider>
          )}
        </span>
        <strong>{done ? (done.steps.every((step) => step.ok) ? "Shipped" : "Partly shipped") : "Ship these changes"}</strong>
        <button className="button button-quiet icon-button" onClick={onClose} aria-label="Close">
          <X size={14} aria-hidden="true" />
        </button>
      </header>
      {!info && !problem && (
        <p className="muted small">
          <Loader2 size={12} className="spin" aria-hidden="true" /> Looking at the repository…
        </p>
      )}
      {state && !state.repo && <p className="muted small">{state.problem}</p>}
      {!done && followIt}
      {done ? (
        <div className="ship-done" role="status">
          <ul className="ship-steps">
            {done.steps.map((step) => (
              <li key={step.name} data-ok={step.ok || undefined}>
                {step.ok ? <Check size={13} aria-hidden="true" /> : <X size={13} aria-hidden="true" />}
                <span>{step.detail}</span>
              </li>
            ))}
          </ul>
          {done.url && (
            <a className="button button-primary" href={done.url} target="_blank" rel="noreferrer">
              <ExternalLink size={13} aria-hidden="true" /> Open the pull request
            </a>
          )}
          {followIt}
        </div>
      ) : (
        state?.repo && (
          <form
            className="ship-form"
            onSubmit={(event) => {
              event.preventDefault();
              void ship();
            }}
          >
            {state.on_base && (
              <p className="muted small">You&apos;re on {state.base}, so this makes a new branch.</p>
            )}
            {files.length === 0 ? (
              <p className="muted small">Nothing to commit: every change is committed already.</p>
            ) : (
              <div className="ship-files" role="group" aria-label="Files to commit">
                {GROUPS.map(({ whose, title, note }) => (
                  <FileGroup
                    key={whose}
                    title={title}
                    note={note}
                    files={files.filter((f) => f.whose === whose)}
                    chosen={chosen}
                    onChoose={setChosen}
                    unfolded={whose === "both"}
                  />
                ))}
              </div>
            )}
            <label className="ship-field">
              <span>
                <GitBranch size={12} aria-hidden="true" /> Branch
              </span>
              <input className="mono" value={branch} onChange={(e) => setBranch(e.target.value)} required />
            </label>
            <label className="ship-field">
              <span>Title</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
            </label>
            <label className="ship-field">
              <span>Description</span>
              <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={6} />
            </label>
            <label className="ship-check">
              <input type="checkbox" checked={push} disabled={!state.remote} onChange={(e) => setPush(e.target.checked)} />
              <span>
                Push to origin
                {!state.remote && <span className="muted small"> · there&apos;s no remote called origin</span>}
              </span>
            </label>
            <label className="ship-check">
              <input
                type="checkbox"
                checked={push && pr}
                disabled={!push || !canPr}
                onChange={(e) => setPr(e.target.checked)}
              />
              <span>
                Open a pull request into <span className="mono">{state.base || "the base branch"}</span>
                {!state.github && state.remote && <span className="muted small"> · origin isn&apos;t on GitHub</span>}
                {state.github && !state.gh && (
                  <span className="muted small"> · needs GitHub&apos;s gh, signed in</span>
                )}
              </span>
            </label>
            {state.github && !state.gh && <CommandLine command="gh auth login" />}
            <button className="button button-primary" disabled={busy || !ready || chosen.size === 0}>
              {busy ? "Working…" : label}
            </button>
            {!ready && <p className="muted small">Wait for the turn to finish first.</p>}
          </form>
        )
      )}
      {problem && <p className="ship-problem small" role="alert">{problem}</p>}
    </section>
  );
}

const GROUPS = [
  { whose: "agent", title: "Changed by Zwans", note: "" },
  {
    whose: "both",
    title: "With your changes too",
    note: "A file is committed whole, so ticking one commits your changes with it.",
  },
  { whose: "you", title: "Changed only by you", note: "" },
] as const;

/** One kind of changed file, folded to a line that says how many of them go in the commit. */
function FileGroup(props: {
  title: string;
  note: string;
  files: OwnedChange[];
  chosen: Set<string>;
  onChoose: (chosen: Set<string>) => void;
  unfolded: boolean;
}) {
  const { title, note, files, chosen, onChoose, unfolded } = props;
  if (files.length === 0) return null;
  const going = files.filter((f) => chosen.has(f.path)).length;
  const choose = (path: string, yes: boolean) => {
    const next = new Set(chosen);
    if (yes) next.add(path);
    else next.delete(path);
    onChoose(next);
  };
  return (
    <details className="ship-group" open={unfolded}>
      <summary>
        <ChevronRight size={13} aria-hidden="true" />
        <span>{title}</span>
        <span className="muted small">
          {going} of {files.length} going in
        </span>
      </summary>
      {note && <p className="muted small">{note}</p>}
      <ul>
        {files.map((file) => (
          <li key={file.path}>
            <label className="ship-check">
              <input
                type="checkbox"
                checked={chosen.has(file.path)}
                onChange={(e) => choose(file.path, e.target.checked)}
              />
              <span className="mono ship-path">{file.path}</span>
              {file.status !== "changed" && (
                <span className="muted small">{file.status === "added" ? "new" : "deleted"}</span>
              )}
            </label>
          </li>
        ))}
      </ul>
    </details>
  );
}
