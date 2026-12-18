"use client";

import { ArrowUp, ChevronUp, Cpu, Folder, FolderOpen, MessageCircle, Play, Plus, ScrollText, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { ModelMenu } from "@/components/ModelPicker";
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
import { dayLabel, leaf, recentFolders, tilde } from "@/lib/home";
import { savePrefs } from "@/lib/prefs";
import { usePrefs } from "@/lib/usePrefs";

const MODES: { id: Mode; label: string; about: string }[] = [
  { id: "read-only", label: "Read-only", about: "Read-only: Zwans reads and searches, and changes nothing" },
  { id: "ask", label: "Ask", about: "Ask: Zwans asks before it changes files or runs commands" },
  { id: "auto", label: "Auto", about: "Auto: Zwans edits files without asking; the policy's rules still apply" },
];
const CHAT_ABOUT = "A chat has no folder, and no file or command tools: only a conversation.";

/** What's open above the box, one at a time. */
type Tray = "folder" | "model" | "key" | null;

/** Start a task, a chat or the demo. It's draft 08 ("Docked") of docs/design/landing: the page
 * is an empty session. The box sits at the foot, where it stays once the session starts, the
 * folder and the model are two chips above it whose trays slide up over the page, and the
 * middle holds a few ways to begin. */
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
  const [tray, setTray] = useState<Tray>(null);
  const prefs = usePrefs();
  const [chosenMode, setMode] = useState<Mode | null>(null);
  const mode: Mode = chosenMode ?? prefs.newMode;
  const [busy, setBusy] = useState<"start" | "demo" | "resume" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [canPick, setCanPick] = useState(false);
  const [picked, setPicked] = useState<string | null>(null); // a model other than the config's
  const model = picked ?? (prefs.newModel || demo?.model) ?? "";
  const box = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    // Only the desktop app can open a folder dialog, and only the browser can tell.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setCanPick(Boolean(window.zwansDesktop));
    // The box is what the page is for. The autofocus attribute alone is skipped when the
    // page arrives while its window isn't the one in front.
    if (document.activeElement === document.body) box.current?.focus();
  }, []);

  useEffect(() => {
    // The tray is above its chip, so Tab wouldn't reach it: opening it goes to what's picked.
    if (tray !== "folder") return;
    const first = document.querySelector<HTMLElement>('#dock-folder [aria-checked="true"], #dock-folder input, #dock-folder button');
    first?.focus();
  }, [tray]);

  useEffect(() => {
    if (!tray) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setTray(null);
      box.current?.focus();
    };
    // A tray lies over the page, so a press anywhere off the dock puts it away.
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Element && !event.target.closest(".home-dock")) setTray(null);
    };
    document.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", outside);
    };
  }, [tray]);

  // A failed attempt from the latest run that had one: a real transcript to read.
  const failedRun = useMemo(() => [...(runs ?? [])].reverse().find((r) => r.summary.passed < r.summary.attempts), [runs]);
  const { data: failedReport } = useApi<Report>(failedRun ? `/api/evals/${encodeURIComponent(failedRun.name)}` : null);
  const failed = failedReport?.attempts.find((a) => a.status === "failed" && a.transcript);

  const folders = useMemo(() => recentFolders(sessions?.saved), [sessions]);
  const latest = folders[0];
  const folder = (workspace ?? latest?.path ?? "").trim();
  const listed = folders.some((f) => f.path === folder);
  const ready = chat || Boolean(folder);
  // With no dialog to open, a path is typed: at once when there's nothing to list.
  const typed = typing || (sessions !== undefined && folders.length === 0 && !canPick);

  const go = (id: string) => router.push(`/session/?id=${encodeURIComponent(id)}`);
  const failedWith = (err: unknown) => {
    setProblem(err instanceof Error ? err.message : String(err));
    setBusy(null);
  };
  const shut = () => {
    setTray(null);
    box.current?.focus();
  };

  const start = async (event: React.SyntheticEvent) => {
    event.preventDefault();
    if (busy !== null) return;
    if (!ready) return setTray("folder");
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
      failedWith(err);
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
      failedWith(err);
    }
  };

  const carryOn = async (id: string) => {
    setBusy("resume");
    try {
      await api<SessionStatus>(`/api/sessions/${encodeURIComponent(id)}/open`, { method: "POST" });
    } catch {
      // The session's page tries once more and says why it can't be resumed.
    }
    go(id);
  };

  const anotherFolder = async () => {
    if (!canPick) {
      setWorkspace("");
      return setTyping(true);
    }
    const chosen = await window.zwansDesktop?.pickFolder();
    if (!chosen) return;
    setWorkspace(chosen);
    shut();
  };

  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Zwans</h1>
        <TokenMissing />
      </main>
    );
  }

  const toggle = (what: Exclude<Tray, null>) => setTray(tray === what ? null : what);
  const folderRow = (path: string, title: string, when: string) => (
    <button
      key={path}
      type="button"
      role="radio"
      aria-checked={folder === path}
      className="dock-pick"
      title={path}
      onClick={() => {
        setWorkspace(path);
        setTyping(false);
        shut();
      }}
    >
      <span className="dock-dot" aria-hidden="true" />
      <span className="dock-path mono">
        <bdi>{tilde(path)}</bdi>
      </span>
      <span className="dock-last">{title}</span>
      <span className="dock-when">{when}</span>
    </button>
  );

  return (
    <main className="home">
      <h1 className="sr-only">{chat ? "What do you want to ask?" : "What should Zwans work on?"}</h1>
      <div className="home-empty">
        <div className="starters">
          <svg className="starters-mark" viewBox="286 225 452 574" aria-hidden="true">
            <path d="M286.530 798.720V788.290L588.020 242.660H422.940Q394.270 242.660 376.460 255.690Q358.650 268.720 344.750 293.920L304.780 364.300H296.090L302.170 225.280H727.040V235.710L425.550 781.340H614.960Q643.630 781.340 660.570 767.880Q677.520 754.410 691.420 729.210L728.780 659.700H737.470L731.380 798.720Z" />
          </svg>
          <button type="button" className="starter" onClick={() => void startDemo()} disabled={busy !== null}>
            <Play size={15} aria-hidden="true" />
            <span className="starter-what">{busy === "demo" ? "Starting the demo…" : "Watch the demo"}</span>
            <span className="starter-hint">no key needed</span>
          </button>
          {latest && (
            <button type="button" className="starter" title={latest.title} onClick={() => void carryOn(latest.id)} disabled={busy !== null}>
              <Folder size={15} aria-hidden="true" />
              <span className="starter-what">Carry on in {leaf(latest.path)}</span>
              <span className="starter-hint">{dayLabel(latest.when)}</span>
            </button>
          )}
          <button
            type="button"
            className="starter"
            title={chat ? "Zwans reads and changes a project with its tools" : CHAT_ABOUT}
            onClick={() => {
              setChat(!chat);
              if (tray === "folder") setTray(null);
              box.current?.focus();
            }}
          >
            {chat ? <FolderOpen size={15} aria-hidden="true" /> : <MessageCircle size={15} aria-hidden="true" />}
            <span className="starter-what">{chat ? "Work in a folder" : "Just chat"}</span>
          </button>
          {failed && failedRun && (
            <Link
              className="starter"
              href={`/evals/transcript/?run=${encodeURIComponent(failedRun.name)}&file=${encodeURIComponent(failed.transcript)}`}
            >
              <ScrollText size={15} aria-hidden="true" />
              <span className="starter-what">Read a failed eval attempt</span>
              <span className="starter-hint">{failed.task}</span>
            </Link>
          )}
          {demo?.credential_problem && (
            <button type="button" className="starter starter-warn" aria-expanded={tray === "key"} aria-controls="dock-key" onClick={() => toggle("key")}>
              <TriangleAlert size={15} aria-hidden="true" />
              <span className="starter-what">Can&apos;t reach a model</span>
            </button>
          )}
        </div>
      </div>

      <form className="composer glass home-dock" onSubmit={start}>
        {problem && <div className="notice notice-bad">{problem}</div>}
        {/* The trays open over the page from here, so nothing below or above them moves. */}
        <div className="dock-anchor">
        {demo?.credential_problem && (
          <div id="dock-key" className="dock-tray dock-help" data-open={tray === "key" || undefined} inert={tray !== "key"}>
            <Ticks text={demo.credential_problem} /> Then restart <code>zwans serve</code>. A local model and the demo need no key.
          </div>
        )}
        <div
          id="dock-folder"
          className="dock-tray"
          role="radiogroup"
          aria-label="Folder to work in"
          data-open={(tray === "folder" && !chat) || undefined}
          inert={tray !== "folder" || chat}
        >
          {folder && !listed && !typed && folderRow(folder, "The folder you chose", "")}
          {folders.map((f) => folderRow(f.path, f.title, dayLabel(f.when)))}
          {typed ? (
            <label className="dock-pick dock-typed">
              <span className="dock-dot" data-on={(Boolean(folder) && !listed) || undefined} aria-hidden="true" />
              <input
                className="mono"
                placeholder="/path/to/project"
                aria-label="Folder to work in"
                autoFocus={typing}
                value={listed ? "" : (workspace ?? "")}
                onChange={(e) => setWorkspace(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter") return;
                  e.preventDefault(); // Return takes the path; it doesn't start the session
                  shut();
                }}
              />
            </label>
          ) : (
            <button type="button" className="dock-pick dock-other" onClick={() => void anotherFolder()}>
              <Plus size={14} aria-hidden="true" />
              <span>{canPick ? "Choose a folder…" : "Another folder"}</span>
            </button>
          )}
        </div>
        {/* Always there, so its list is ready before the tray opens and nothing jumps. */}
        <div id="dock-model" className="dock-tray dock-models" data-open={tray === "model" || undefined} inert={tray !== "model"}>
          <ModelMenu
            model={model}
            open={tray === "model"}
            onChoose={(name) => {
              setPicked(name);
              savePrefs({ newModel: name === demo?.model ? "" : name });
            }}
            onError={setProblem}
            onDone={shut}
          />
        </div>

        </div>

        <div className="dock-chips">
          {!chat && (
            <button
              type="button"
              className="dock-chip"
              aria-expanded={tray === "folder"}
              aria-controls="dock-folder"
              aria-label={folder ? `Folder: ${folder}. Choose another` : "Choose a folder to work in"}
              title={folder || undefined}
              onClick={() => toggle("folder")}
            >
              <Folder size={13} aria-hidden="true" />
              <span className="dock-chip-text mono">
                <bdi>{folder ? tilde(folder) : "Choose a folder"}</bdi>
              </span>
              <ChevronUp size={13} className="dock-chev" aria-hidden="true" />
            </button>
          )}
          {model && (
            <button
              type="button"
              className="dock-chip dock-chip-fixed"
              aria-expanded={tray === "model"}
              aria-controls="dock-model"
              aria-label={`Model: ${model}. Choose another`}
              onClick={() => toggle("model")}
            >
              <Cpu size={13} aria-hidden="true" />
              <span className="dock-chip-text dock-chip-model mono">{model}</span>
              <ChevronUp size={13} className="dock-chev" aria-hidden="true" />
            </button>
          )}
        </div>

        <div className="composer-field">
          <textarea
            ref={box}
            className="textarea"
            rows={2}
            autoFocus
            placeholder={
              chat
                ? "Ask Zwans anything. Enter sends, Shift+Enter adds a line."
                : folder
                  ? `Describe a task for ${leaf(folder)}. Enter starts it, Shift+Enter adds a line.`
                  : "Choose a folder above, then describe the task."
            }
            aria-label={chat ? "Message" : "Task"}
            value={task}
            onChange={(e) => setTask(e.target.value)}
            onKeyDown={(e) => {
              // Return starts, as it sends in a session; Shift+Return adds a line.
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) void start(e);
            }}
          />
          <div className="composer-foot">
            {!chat && (
              <div className="mode-toggle" role="radiogroup" aria-label="Permissions">
                {MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    role="radio"
                    aria-checked={mode === m.id}
                    className={mode === m.id ? "on" : undefined}
                    title={m.about}
                    onClick={() => setMode(m.id)}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
            )}
            {/* Either the note fills the row or a spacer does: the button stays at its end. */}
            {chat ? <span className="muted small dock-note">No folder and no tools: only a conversation.</span> : <span style={{ flex: 1 }} />}
            <button
              className="button button-primary icon-button"
              disabled={busy !== null}
              aria-label={busy === "start" ? "Starting" : chat ? "Start chat" : "Start"}
              title={ready ? "Start (Return)" : "Choose a folder to work in first"}
            >
              <ArrowUp size={16} aria-hidden="true" />
            </button>
          </div>
        </div>
      </form>
    </main>
  );
}
