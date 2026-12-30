"use client";

import { ChevronRight, GitPullRequest, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { diffBlocks, diffStat } from "@/lib/activity";
import type { SessionChanges, UndoableTurns } from "@/lib/api";
import { splitDiff } from "@/lib/diff";
import { DiffBody } from "./DiffBody";
import { Rolling } from "./Impact";
import { Unfold } from "./inspector/Feel";
import { ShipBox } from "./ShipBox";

interface Props {
  data: SessionChanges | null;
  undoable: UndoableTurns | null;
  /** Unset while a turn runs: nothing can be undone then. */
  onUndo?: (turn: number) => void;
  /** The session, to ship its changes as a commit, a push and a pull request. */
  sessionId?: string;
  /** False while a turn runs. */
  canShip?: boolean;
}

const MARK = { added: "A", changed: "M", deleted: "D" } as const;

/**
 * The side pane's Changes tab: every file the session has changed so far, from its first
 * checkpoint to now, each opening to its diff, and the turns it can be put back to. It comes
 * from the checkpoints, so what Bash changed is here as well as what the edit tools did.
 */
export function ChangesPanel({ data, undoable, onUndo, sessionId, canShip = false }: Props) {
  const [shipping, setShipping] = useState(false);
  const [ships, setShips] = useState(0); // each opening looks at the repository afresh
  const [undoing, setUndoing] = useState(false);
  const diffs = useMemo(() => {
    const byPath = new Map<string, string>();
    for (const part of splitDiff(data?.diff ?? "")) if (part.path) byPath.set(part.path, part.text);
    return byPath;
  }, [data?.diff]);
  // Which files changed since they were last looked up, to light their lines. Nothing did
  // when the list first comes.
  const [seen, setSeen] = useState<{ diffs: Map<string, string>; fresh: Set<string> } | null>(null);
  if (data && !data.problem && seen?.diffs !== diffs) {
    const fresh = seen ? [...diffs].filter(([path, diff]) => seen.diffs.get(path) !== diff).map(([path]) => path) : [];
    setSeen({ diffs, fresh: new Set(fresh) });
  }
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (path: string) =>
    setOpen((was) => {
      const next = new Set(was);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  if (data === null) return <div className="inspector muted small shimmer-line">Looking for changes…</div>;
  if (data.problem) {
    return (
      <div className="inspector">
        <h2>Changes</h2>
        <p className="muted small">{data.problem}</p>
      </div>
    );
  }

  const files = data.changes;
  const allOpen = files.length > 0 && files.every((f) => open.has(f.path));

  return (
    <div className="inspector changes">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>Changes</h2>
        <span className="row" style={{ gap: 8 }}>
          {files.length > 0 && <Counts diff={data.diff} />}
          {sessionId && files.length > 0 && !shipping && (
            <button
              className="button button-small ship-open"
              onClick={() => {
                setShips((n) => n + 1);
                setShipping(true);
              }}
              title="Commit these changes on a branch, push it, and open a pull request"
            >
              <GitPullRequest size={13} aria-hidden="true" /> Ship
            </button>
          )}
        </span>
      </div>
      {sessionId && (
        <Unfold open={shipping}>
          <ShipBox key={ships} sessionId={sessionId} ready={canShip} onClose={() => setShipping(false)} />
        </Unfold>
      )}
      {files.length === 0 ? (
        <div className="changes-empty">
          <span className="changes-ghost" aria-hidden="true">
            <span />
            <span data-line="del" />
            <span data-line="add" />
            <span />
          </span>
          <p>Nothing changed yet.</p>
          <p className="muted small">Files the session writes, edits or deletes show here, with their diffs.</p>
        </div>
      ) : (
        <>
          <div className="row changes-head">
            <span className="muted small">
              {files.length} file{files.length === 1 ? "" : "s"} since the session started
            </span>
            <button
              className="button button-quiet button-small"
              onClick={() => setOpen(allOpen ? new Set() : new Set(files.map((f) => f.path)))}
            >
              {allOpen ? "Collapse all" : "Expand all"}
            </button>
          </div>
          <ul className="changes-files">
            {files.map((file) => {
              const diff = diffs.get(file.path) ?? "";
              const shown = open.has(file.path);
              const slash = file.path.lastIndexOf("/");
              return (
                <li
                  key={file.path}
                  className="changes-file"
                  data-open={shown || undefined}
                  data-fresh={seen?.fresh.has(file.path) || undefined}
                >
                  {/* Keyed by what changed, so a file edited again is lit again. */}
                  {seen?.fresh.has(file.path) && <span key={diff.length} className="changes-lit" aria-hidden="true" />}
                  <button className="changes-file-row" aria-expanded={shown} onClick={() => toggle(file.path)}>
                    <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
                    <span className="changes-mark" data-status={file.status} title={file.status}>
                      {MARK[file.status]}
                    </span>
                    <span className="changes-path mono" title={file.path}>
                      <span className="changes-path-in">
                        {slash >= 0 && <span className="changes-dir">{file.path.slice(0, slash + 1)}</span>}
                        {file.path.slice(slash + 1)}
                      </span>
                    </span>
                    {file.whose && file.whose !== "agent" && (
                      <span className="muted small">{file.whose === "you" ? "yours" : "yours too"}</span>
                    )}
                    {diff && <Counts diff={diff} />}
                  </button>
                  <Unfold open={shown}>
                    <div className="changes-diff">
                      {diff ? <DiffBody text={diff} /> : <p className="muted small">No text diff (a binary file).</p>}
                    </div>
                  </Unfold>
                </li>
              );
            })}
          </ul>
          {data.cut && (
            <p className="muted small">The diff was too long to send whole, so the last files may be cut short.</p>
          )}
        </>
      )}
      {undoable && undoable.turns.length > 0 && (
        <section className="changes-turns">
          <button className="act-heading" aria-expanded={undoing} onClick={() => setUndoing(!undoing)}>
            <ChevronRight size={13} className="changes-chevron" aria-hidden="true" />
            <h3>Put back to before a turn</h3>
            <span className="act-summary muted" data-shown>
              {undoable.turns.length} turn{undoable.turns.length === 1 ? "" : "s"}
            </span>
          </button>
          <Unfold open={undoing}>
            <ul>
              {undoable.turns.map((turn) => (
                <li key={turn.turn} className="changes-turn">
                  <span className="changes-turn-n mono">{turn.turn}</span>
                  <span className="changes-turn-prompt" title={turn.prompt}>
                    {turn.prompt || "(no prompt)"}
                    <span className="muted small">
                      {" "}
                      · {turn.changes.length} file
                      {turn.changes.length === 1 ? "" : "s"}
                    </span>
                  </span>
                  <button
                    className="button button-quiet button-small"
                    disabled={!onUndo}
                    onClick={() => onUndo?.(turn.turn)}
                    title={onUndo ? `Undo turn ${turn.turn} and everything after it` : "Wait for the turn to finish"}
                  >
                    <RotateCcw size={12} aria-hidden="true" /> Undo
                  </button>
                </li>
              ))}
            </ul>
          </Unfold>
        </section>
      )}
    </div>
  );
}

/** "+12 −3" and five blocks, as on an edit's card, whose numbers roll when the file changes
 * again and whose blocks turn over. */
function Counts({ diff }: { diff: string }) {
  const { added, removed } = diffStat(diff);
  if (added + removed === 0) return null;
  const about = `${added} line${added === 1 ? "" : "s"} added, ${removed} removed`;
  return (
    <span className="diff-count" title={about} role="img" aria-label={about}>
      <span className="diff-count-add">
        +<Rolling value={String(added)} />
      </span>
      <span className="diff-count-del">
        −<Rolling value={String(removed)} />
      </span>
      <span className="diff-blocks" aria-hidden="true">
        {diffBlocks(added, removed).map((block, i) => (
          <span key={`${i}${block}`} data-block={block} />
        ))}
      </span>
    </span>
  );
}
