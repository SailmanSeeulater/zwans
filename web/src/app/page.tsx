"use client";

import { ArrowUp, Check, FolderOpen, MessageCircle, Play, Plus, ScrollText, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Fold, Reveal } from "@/components/Fold";
import { ModelPicker } from "@/components/ModelPicker";
import { Ticks } from "@/components/Ticks";
import { TokenMissing, useApi, useHasToken } from "@/components/useApi";
import {
  api,
  rememberFirstPrompt,
  type DemoInfo,
  type Mode,
  type Report,
  type RunListing,
  type SessionList,
  type SessionStatus,
} from "@/lib/api";
import { dayLabel, leaf, recentFolders, tilde, type RecentFolder } from "@/lib/home";
import { savePrefs } from "@/lib/prefs";
import { usePrefs } from "@/lib/usePrefs";

const MODES: { id: Mode; label: string; about: string }[] = [
  { id: "read-only", label: "Read-only", about: "Reads and searches; changes nothing" },
  { id: "ask", label: "Ask", about: "Asks before each edit or command" },
  { id: "auto", label: "Auto", about: "Edits and local commands run without asking" },
];
const CHAT_ABOUT = "A chat has no folder, and no file or command tools: only a conversation.";
const SHOWN = 3; // folders listed before "more"

/** What opens under the foot's line, one at a time. */
type Open = "mode" | "demo" | "key" | null;

/** Start a task, a chat or the demo. It's draft 07 ("Resume") of docs/design/landing: the box
 * to type in, the folders you work in with the latest picked, and everything else as one
 * line that opens where it is. */
export default function HomePage() {
  const hasToken = useHasToken();
  const router = useRouter();
  const { data: sessions } = useApi<SessionList>(hasToken ? "/api/sessions" : null);
  const { data: demo } = useApi<DemoInfo>(hasToken ? "/api/demo" : null);
  const { data: runs } = useApi<RunListing[]>(hasToken ? "/api/evals" : null);
  const [task, setTask] = useState("");
  const [workspace, setWorkspace] = useState<string | null>(null); // null: the latest folder
  const [typing, setTyping] = useState(false); // a path typed by hand
  const [chat, setChat] = useState(false);
  const [open, setOpen] = useState<Open>(null);
  const [rest, setRest] = useState(false); // the folders after the first few
  const prefs = usePrefs();
  const [chosenMode, setMode] = useState<Mode | null>(null);
  const mode: Mode = chosenMode ?? prefs.newMode;
  const [busy, setBusy] = useState<"start" | "demo" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [canPick, setCanPick] = useState(false);
  const [picked, setPicked] = useState<string | null>(null); // a model other than the config's
  const model = picked ?? (prefs.newModel || demo?.model) ?? "";

  useEffect(() => {
    // Only the desktop app can open a folder dialog, and only the browser can tell.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setCanPick(Boolean(window.zwansDesktop));
  }, []);

  // A failed attempt from the latest run that had one: a real transcript to read.
  const failedRun = useMemo(() => [...(runs ?? [])].reverse().find((r) => r.summary.passed < r.summary.attempts), [runs]);
  const { data: failedReport } = useApi<Report>(failedRun ? `/api/evals/${encodeURIComponent(failedRun.name)}` : null);
  const failed = failedReport?.attempts.find((a) => a.status === "failed" && a.transcript);

  const folders = useMemo(() => recentFolders(sessions?.saved), [sessions]);
  const folder = (workspace ?? folders[0]?.path ?? "").trim();
  const listed = folders.some((f) => f.path === folder);
  const ready = chat || Boolean(folder);
  // With nothing to list and no dialog to open, the place to type a path is already there.
  const typed = typing || (sessions !== undefined && folders.length === 0 && !canPick);
  const more = Math.max(0, folders.length - SHOWN);

  const go = (id: string) => router.push(`/session/?id=${encodeURIComponent(id)}`);

  const start = async (event: React.SyntheticEvent) => {
    event.preventDefault();
    if (!ready || busy !== null) return;
    setBusy("start");
    setProblem(null);
    try {
      const status = await api<SessionStatus>("/api/sessions", {
        method: "POST",
        // Without a pick, the server uses the config's model, as it always has.
        body: JSON.stringify({ ...(chat ? { chat: true } : { workspace: folder, mode }), ...(picked ? { model: picked } : {}) }),
      });
      if (task.trim()) rememberFirstPrompt(status.id, task.trim());
      go(status.id);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
      setBusy(null);
    }
  };

  const startDemo = async () => {
    setBusy("demo");
    setProblem(null);
    try {
      const status = await api<SessionStatus>("/api/sessions", {
        method: "POST",
        body: JSON.stringify({ demo: true, mode: "ask" }),
      });
      if (demo?.prompts[0]) rememberFirstPrompt(status.id, demo.prompts[0]);
      go(status.id);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
      setBusy(null);
    }
  };

  const anotherFolder = async () => {
    if (!canPick) {
      setWorkspace("");
      return setTyping(true);
    }
    const chosen = await window.zwansDesktop?.pickFolder();
    if (chosen) setWorkspace(chosen);
  };

  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Zwans</h1>
        <TokenMissing />
      </main>
    );
  }

  const row = (f: RecentFolder) => (
    <button
      key={f.path}
      type="button"
      role="radio"
      aria-checked={folder === f.path}
      className="start-pick"
      title={f.path}
      onClick={() => {
        setWorkspace(f.path);
        setTyping(false);
      }}
    >
      <span className="start-dot" aria-hidden="true" />
      <span className="start-path mono">
        <bdi>{tilde(f.path)}</bdi>
      </span>
      <span className="start-last">{f.title}</span>
      <span className="start-when">{dayLabel(f.when)}</span>
    </button>
  );
  const toggle = (what: Exclude<Open, null>) => setOpen(open === what ? null : what);

  return (
    <main className="page home">
      <form className="start" onSubmit={start}>
        <h1 className="sr-only">{chat ? "What do you want to ask?" : "What should Zwans work on?"}</h1>
        <div className="start-box">
          <textarea
            className="start-task"
            rows={1}
            autoFocus
            placeholder={chat ? "Ask anything" : folder ? `New task in ${leaf(folder)}` : "Pick a folder, then describe the task"}
            aria-label={chat ? "Message" : "Task"}
            value={task}
            onChange={(e) => setTask(e.target.value)}
            onKeyDown={(e) => {
              // Return starts, as it sends in a session; Shift+Return adds a line.
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) void start(e);
            }}
          />
          <button
            className="start-send"
            disabled={busy !== null || !ready}
            aria-label={busy === "start" ? "Starting" : chat ? "Start chat" : "Start"}
            title={ready ? "Start (Return)" : "Pick a folder to work in first"}
          >
            <ArrowUp size={16} strokeWidth={2.4} aria-hidden="true" />
          </button>
        </div>
        {problem && <div className="notice notice-bad">{problem}</div>}

        {chat ? (
          <p className="start-head">{CHAT_ABOUT}</p>
        ) : (
          <>
            <p className="start-head" id="start-in">
              Start in
            </p>
            <div role="radiogroup" aria-labelledby="start-in">
              {folder && !listed && !typed && (
                <button type="button" role="radio" aria-checked="true" className="start-pick" title={folder}>
                  <span className="start-dot" aria-hidden="true" />
                  <span className="start-path mono">
                    <bdi>{tilde(folder)}</bdi>
                  </span>
                  <span className="start-last">The folder you chose</span>
                </button>
              )}
              {folders.slice(0, SHOWN).map(row)}
              <Reveal id="start-rest" open={rest}>
                {folders.slice(SHOWN).map(row)}
              </Reveal>
              {typed ? (
                <label className="start-pick start-typed">
                  <span className="start-dot" data-on={(Boolean(folder) && !listed) || undefined} aria-hidden="true" />
                  <input
                    className="mono"
                    placeholder="/path/to/project"
                    aria-label="Folder to work in"
                    autoFocus={typing}
                    value={listed ? "" : (workspace ?? "")}
                    onChange={(e) => setWorkspace(e.target.value)}
                  />
                </label>
              ) : (
                <button type="button" className="start-pick start-other" onClick={() => void anotherFolder()}>
                  <Plus size={14} aria-hidden="true" />
                  <span>{canPick ? "Choose a folder…" : "Another folder"}</span>
                </button>
              )}
            </div>
          </>
        )}

        <div className="start-foot">
          {!chat && more > 0 && (
            <Fold open={rest} onToggle={() => setRest(!rest)} controls="start-rest">
              {rest ? "Fewer" : `${more} more`}
            </Fold>
          )}
          {!chat && (
            <Fold open={open === "mode"} onToggle={() => toggle("mode")} controls="start-mode">
              {MODES.find((m) => m.id === mode)?.label}
            </Fold>
          )}
          {model && (
            <ModelPicker
              model={model}
              onChoose={(name) => {
                setPicked(name);
                savePrefs({ newModel: name === demo?.model ? "" : name });
              }}
              onError={setProblem}
            />
          )}
          <Fold open={open === "demo"} onToggle={() => toggle("demo")} controls="start-demo">
            Demo
          </Fold>
          <button
            type="button"
            className="fold"
            title={chat ? "Zwans reads and changes a project with its tools" : CHAT_ABOUT}
            onClick={() => {
              setChat(!chat);
              if (open === "mode") setOpen(null);
            }}
          >
            {chat ? <FolderOpen size={13} aria-hidden="true" /> : <MessageCircle size={13} aria-hidden="true" />}
            {chat ? "Work in a folder" : "Just chat"}
          </button>
          {demo?.credential_problem && (
            <Fold open={open === "key"} onToggle={() => toggle("key")} controls="start-key" className="fold-warn">
              <TriangleAlert size={13} aria-hidden="true" />
              Can&apos;t reach a model
            </Fold>
          )}
        </div>

        <Reveal id="start-mode" open={open === "mode" && !chat}>
          <div className="start-opts" role="radiogroup" aria-label="Permission mode">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                role="radio"
                aria-checked={mode === m.id}
                className="start-opt"
                onClick={() => {
                  setMode(m.id);
                  setOpen(null);
                }}
              >
                <span>{m.label}</span>
                <span className="start-hint">{m.about}</span>
                <Check size={14} className="start-tick" aria-hidden="true" />
              </button>
            ))}
          </div>
        </Reveal>
        <Reveal id="start-demo" open={open === "demo"}>
          <div className="start-opts">
            <button type="button" className="start-opt" onClick={() => void startDemo()} disabled={busy !== null}>
              <Play size={15} aria-hidden="true" />
              <span>{busy === "demo" ? "Starting…" : "Fix a failing test"}</span>
              <span className="start-hint">a scripted model, the real tools, no key</span>
            </button>
            {failed && failedRun && (
              <Link
                className="start-opt"
                href={`/evals/transcript/?run=${encodeURIComponent(failedRun.name)}&file=${encodeURIComponent(failed.transcript)}`}
              >
                <ScrollText size={15} aria-hidden="true" />
                <span>
                  {failed.task}, attempt {failed.repeat}
                </span>
                <span className="start-hint">a failed eval attempt, to read</span>
              </Link>
            )}
          </div>
        </Reveal>
        {demo?.credential_problem && (
          <Reveal id="start-key" open={open === "key"}>
            <p className="start-help">
              <Ticks text={demo.credential_problem} /> Then restart <code>zwans serve</code>. The demo needs no key.
            </p>
          </Reveal>
        )}
      </form>
    </main>
  );
}
