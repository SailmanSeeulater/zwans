"use client";

import { Loader2, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type FileChange, type Undoing } from "@/lib/api";

interface Props {
  sessionId: string;
  turn: number;
  busy: boolean;
  /** `overwrite`: the person's changes to the same files go too. */
  onUndo: (overwrite: boolean) => void;
  onCancel: () => void;
}

/**
 * Asks before an undo, with what it would do to the files as they are now. Files only the
 * person changed are left alone; where they changed the agent's since, that's said apart, and
 * the button says it takes those too.
 */
export function UndoConfirm({ sessionId, turn, busy, onUndo, onCancel }: Props) {
  const [found, setFound] = useState<Undoing | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    api<Undoing>(`/api/sessions/${encodeURIComponent(sessionId)}/undoing/${turn}`)
      .then((undoing) => current && setFound(undoing))
      .catch((error: unknown) => current && setProblem(error instanceof Error ? error.message : String(error)));
    return () => {
      current = false;
    };
  }, [sessionId, turn]);

  const yours = new Set(found?.yours);
  const theirs = found?.changes.filter((c) => !yours.has(c.path)) ?? [];
  const both = found?.changes.filter((c) => yours.has(c.path)) ?? [];
  return (
    <div className="ask ask-undo" role="group" aria-label="Undo">
      <div className="ask-reason">
        Undo turn {turn} and everything after it? The conversation goes back to before it, and its prompt comes
        back to edit.
      </div>
      {problem && <p className="small" role="alert">{problem}</p>}
      {!found && !problem && (
        <p className="muted small">
          <Loader2 size={12} className="spin" aria-hidden="true" /> Looking at the files…
        </p>
      )}
      {theirs.length > 0 && <Files files={theirs} />}
      {both.length > 0 && (
        <>
          <p className="small">
            You&apos;ve changed {both.length === 1 ? "this one" : "these"} since, and would lose that:
          </p>
          <Files files={both} />
        </>
      )}
      {found?.changes.length === 0 && <p className="muted small">The agent changed no files since then.</p>}
      <p className="muted small">
        Files only you changed stay, and so do commands&apos; effects outside the workspace.
      </p>
      <div className="row">
        <button className="button button-danger" onClick={() => onUndo(both.length > 0)} disabled={busy || !found}>
          <RotateCcw size={13} aria-hidden="true" />
          {busy ? "Undoing…" : both.length > 0 ? "Undo, and lose my changes" : "Undo"}
        </button>
        <button className="button" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function Files({ files }: { files: FileChange[] }) {
  const shown = files.slice(0, 6);
  return (
    <ul className="small mono">
      {shown.map((f) => (
        <li key={f.path}>
          {f.status === "deleted" ? "remove " : "restore "}
          {f.path}
        </li>
      ))}
      {files.length > shown.length && <li>and {files.length - shown.length} more</li>}
    </ul>
  );
}
