"use client";

import { ChartColumn, Check, Download, Ellipsis, Flag, Command, Gauge, Monitor, Palette, PanelLeft, Pencil, Pin, PinOff, Plus, Search, Settings, Trash2, Upload, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, download, type ImportResult, type SavedSession, type SessionList, type SessionStatus } from "@/lib/api";
import { shortcut, useIsMac } from "@/lib/platform";
import { arrange } from "@/lib/sessions";
import { closeDrawer, toggleSidebar } from "@/lib/sidebar";
import { chooseTheme, readChoice, THEMES, type ThemeChoice } from "@/lib/theme";
import { SESSION_CHANGED } from "@/lib/signals";
import { useApi, useHasToken } from "./useApi";
import { useSidebarShows } from "./useSidebar";
import { StatusDot } from "./Working";
import { livenessOf, type Liveness } from "@/lib/working";

const REFRESH_MS = 3_000;
const RECENT = 6;

/** A session as one sidebar row shows it, open or saved. */
interface Row {
  id: string;
  title: string;
  sub: string;
  live: boolean;
  pinned: boolean;
  named: boolean;
  waiting: number;
  state: Liveness | null; // null for a session that isn't open
}

/** The left column. Its top strip, which the window's buttons sit in on the desktop, and its
 * foot stay put; only the sessions between them scroll. */
export function Sidebar() {
  const path = usePathname();
  const currentId = useSearchParams().get("id");
  const router = useRouter();
  const hasToken = useHasToken();
  const mac = useIsMac();
  const { data, reload } = useApi<SessionList>(hasToken ? "/api/sessions" : null, REFRESH_MS);
  const [asking, setAsking] = useState<string | null>(null); // the session a delete is being confirmed for
  const [acting, setActing] = useState<string | null>(null); // the session whose actions show
  const [editing, setEditing] = useState<string | null>(null); // the session being renamed
  const [query, setQuery] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement | null>(null);

  // In a narrow window the sidebar is a drawer: it closes once it has taken you somewhere.
  useEffect(() => closeDrawer(), [path, currentId]);
  useEffect(() => {
    window.addEventListener(SESSION_CHANGED, reload);
    return () => window.removeEventListener(SESSION_CHANGED, reload);
  }, [reload]);
  // An export whose folder isn't on this machine, waiting for one to be chosen.
  const [placing, setPlacing] = useState<{ data: unknown; workspace: string } | null>(null);

  const shown = arrange(data, query, RECENT);
  const statusOf = new Map((data?.live ?? []).map((s) => [s.id, s]));
  const fromStatus = (s: SessionStatus): Row => ({
    id: s.id,
    title: s.title || (s.chat ? "New chat" : "New session"),
    sub: `${s.running ? (s.waiting_for.length ? "waiting for you" : "working") : "idle"} · ${placeOf(s)}`,
    live: true,
    pinned: Boolean(s.pinned),
    named: false,
    waiting: s.waiting_for.length,
    state: livenessOf(s),
  });
  const fromSaved = (s: SavedSession): Row => {
    const status = statusOf.get(s.id);
    const row = status ? fromStatus(status) : null;
    return {
      id: s.id,
      title: s.title || "(no prompt)",
      sub: row?.sub ?? `${placeOf(s)} · ${s.turns} ${s.turns === 1 ? "turn" : "turns"}`,
      live: Boolean(status),
      pinned: s.pinned,
      named: s.named,
      waiting: row?.waiting ?? 0,
      state: row?.state ?? null,
    };
  };

  const resume = async (id: string) => {
    try {
      await api<SessionStatus>(`/api/sessions/${encodeURIComponent(id)}/open`, { method: "POST" });
    } catch {
      // The session's page tries once more and says why it can't be resumed.
    }
    router.push(`/session/?id=${encodeURIComponent(id)}`);
  };

  const failed = (what: string) => (error: unknown) =>
    setProblem(`Couldn't ${what}: ${error instanceof Error ? error.message : String(error)}`);

  const remove = async (id: string) => {
    setAsking(null);
    try {
      await api<void>(`/api/sessions/${encodeURIComponent(id)}/saved`, { method: "DELETE" });
      setProblem(null);
      if (currentId === id && path.startsWith("/session")) router.push("/");
    } catch (error) {
      failed("delete it")(error);
    }
    reload();
  };

  const mark = async (id: string, change: { name?: string; pinned?: boolean }, what: string) => {
    try {
      await api<void>(`/api/sessions/${encodeURIComponent(id)}/saved`, { method: "PATCH", body: JSON.stringify(change) });
      setProblem(null);
    } catch (error) {
      failed(what)(error);
    }
    reload();
  };

  const exportSession = async (id: string) => {
    try {
      await download(`/api/sessions/${encodeURIComponent(id)}/export`, `zwans-session-${id}.json`);
      setProblem(null);
    } catch (error) {
      failed("export it")(error);
    }
  };

  const importSession = async (data: unknown, workspace?: string) => {
    try {
      const made = await api<ImportResult>("/api/sessions/import", {
        method: "POST",
        body: JSON.stringify({ data, ...(workspace && { workspace }) }),
      });
      setPlacing(null);
      setProblem(null);
      reload();
      void resume(made.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        const was = (data as { session?: { workspace?: string } }).session?.workspace ?? "";
        setPlacing({ data, workspace: workspace ?? was });
        setProblem(error.message);
      } else {
        failed("import it")(error);
      }
    }
  };

  const readImport = async (file: File) => {
    let data: unknown;
    try {
      data = JSON.parse(await file.text());
    } catch {
      setProblem(`${file.name} isn't JSON: choose a file that zwans session export or Export wrote.`);
      return;
    }
    await importSession(data);
  };

  // Every action folds the row's actions away again.
  const act = (action: () => void) => {
    setActing(null);
    action();
  };

  const row = (r: Row, extra = "") => {
    const current = path.startsWith("/session") && currentId === r.id;
    const body = (
      <span style={{ minWidth: 0, flex: 1 }}>
        <span className="sidebar-title">
          {r.state && <StatusDot state={r.state} />}
          {r.title}
        </span>
        <span className="sidebar-sub">{r.sub}</span>
      </span>
    );
    return (
      <div key={r.id} className={`sidebar-row ${extra}`} data-asking={asking === r.id || undefined}>
        {editing === r.id ? (
          <RenameField
            title={r.named ? r.title : ""}
            placeholder={r.title}
            onDone={(name) => {
              setEditing(null);
              if (name !== null) void mark(r.id, { name }, "rename it");
            }}
          />
        ) : r.live ? (
          <Link
            href={`/session/?id=${encodeURIComponent(r.id)}`}
            className="sidebar-link"
            aria-current={current ? "page" : undefined}
            onDoubleClick={(e) => {
              e.preventDefault();
              setEditing(r.id);
            }}
          >
            {body}
            {r.waiting > 0 && (
              <span className="sidebar-badge" aria-label={`${r.waiting} waiting`}>
                {r.waiting}
              </span>
            )}
          </Link>
        ) : (
          <button
            className="sidebar-link"
            style={{ border: 0, background: "transparent", font: "inherit", cursor: "pointer", textAlign: "left" }}
            onClick={() => void resume(r.id)}
            onDoubleClick={() => setEditing(r.id)}
            title="Resume this session"
          >
            {body}
          </button>
        )}
        {editing !== r.id && asking !== r.id && (
          <button
            className="sidebar-action sidebar-more"
            onClick={() => setActing(acting === r.id ? null : r.id)}
            aria-expanded={acting === r.id}
            aria-label={`Actions for ${r.title}`}
            title="Pin, rename, export or delete"
          >
            <Ellipsis size={14} aria-hidden="true" />
          </button>
        )}
        {acting === r.id && editing !== r.id && asking !== r.id && (
          <span className="sidebar-actions" role="group" aria-label={`Actions for ${r.title}`}>
            <button
              className="sidebar-action"
              onClick={() => act(() => void mark(r.id, { pinned: !r.pinned }, r.pinned ? "unpin it" : "pin it"))}
              aria-label={`${r.pinned ? "Unpin" : "Pin"} ${r.title}`}
              title={r.pinned ? "Unpin" : "Pin to the top"}
            >
              {r.pinned ? <PinOff size={13} aria-hidden="true" /> : <Pin size={13} aria-hidden="true" />}
              {r.pinned ? "Unpin" : "Pin"}
            </button>
            <button
              className="sidebar-action"
              onClick={() => act(() => setEditing(r.id))}
              aria-label={`Rename ${r.title}`}
              title="Rename"
            >
              <Pencil size={13} aria-hidden="true" />
              Rename
            </button>
            <button
              className="sidebar-action"
              onClick={() => act(() => void exportSession(r.id))}
              aria-label={`Export ${r.title}`}
              title="Export: save this session as a JSON file, to import here or on another machine. Keys and tokens are masked."
            >
              <Download size={13} aria-hidden="true" />
              Export
            </button>
            <button
              className="sidebar-action sidebar-delete"
              onClick={() => act(() => setAsking(r.id))}
              aria-label={`Delete ${r.title}`}
              title="Delete this session. The files it changed stay."
            >
              <Trash2 size={13} aria-hidden="true" />
              Delete
            </button>
          </span>
        )}
        {asking === r.id && (
          <span className="sidebar-confirm" role="group" aria-label={`Delete ${r.title}?`}>
            <button className="button button-danger" onClick={() => void remove(r.id)} autoFocus>
              Delete
            </button>
            <button className="button" onClick={() => setAsking(null)}>
              Keep
            </button>
          </span>
        )}
      </div>
    );
  };

  const anySaved = (data?.saved.length ?? 0) > 0;

  return (
    <nav className="sidebar glass" aria-label="Zwans">
      <div className="sidebar-brand">Zwans</div>
      <div className="sidebar-top">
      <Link href="/" className="sidebar-link" aria-current={path === "/" ? "page" : undefined}>
        <Plus size={16} aria-hidden="true" />
        New session
      </Link>
      <button
        className="sidebar-link button-quiet"
        style={{ border: 0, background: "transparent", font: "inherit", cursor: "pointer", textAlign: "left" }}
        onClick={() => window.dispatchEvent(new Event("zwans:palette"))}
        title="Search sessions, views and commands"
      >
        <Command size={16} aria-hidden="true" />
        Commands
        <span className="kbd" style={{ marginLeft: "auto" }}>
          {shortcut(mac, "K")}
        </span>
      </button>

      {anySaved && (
        <label className="sidebar-search">
          <Search size={14} aria-hidden="true" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setQuery("");
            }}
            placeholder="Find a session"
            aria-label="Find a session by its title, folder or model"
          />
        </label>
      )}
      </div>

      <div className="sidebar-scroll">
      {shown.found ? (
        <>
          <p className="sidebar-heading">
            {shown.found.length ? `${shown.found.length} found` : "No session matches"}
          </p>
          {shown.found.map((s) => row(fromSaved(s)))}
        </>
      ) : (
        <>
          {shown.pinned.length > 0 && <p className="sidebar-heading">Pinned</p>}
          {shown.pinned.map((s) => row(fromSaved(s)))}

          {shown.open.length > 0 && <p className="sidebar-heading">Open</p>}
          {shown.open.map((s) => row(fromStatus(s)))}

          {shown.recent.length > 0 && <p className="sidebar-heading sidebar-recent">Recent</p>}
          {shown.recent.map((s) => row(fromSaved(s), "sidebar-recent"))}
        </>
      )}
      <button
        className="sidebar-link button-quiet sidebar-recent"
        style={{ border: 0, background: "transparent", font: "inherit", cursor: "pointer", textAlign: "left" }}
        onClick={() => picker.current?.click()}
        title="Import a session from a JSON file that Export or zwans session export wrote"
      >
        <Upload size={16} aria-hidden="true" />
        Import a session
      </button>
      <input
        ref={picker}
        type="file"
        accept="application/json,.json"
        hidden
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void readImport(file);
        }}
      />
      {placing && (
        <form
          className="sidebar-import"
          onSubmit={(e) => {
            e.preventDefault();
            if (placing.workspace.trim()) void importSession(placing.data, placing.workspace.trim());
          }}
        >
          <input
            className="sidebar-rename"
            value={placing.workspace}
            onChange={(e) => setPlacing({ ...placing, workspace: e.target.value })}
            placeholder="/path/to/the/project"
            aria-label="The folder to import the session into"
            autoFocus
          />
          <span className="row">
            <button className="button button-primary" type="submit">
              Import here
            </button>
            <button
              className="button"
              type="button"
              onClick={() => {
                setPlacing(null);
                setProblem(null);
              }}
            >
              Cancel
            </button>
          </span>
        </form>
      )}
      {problem && (
        <p className="sidebar-problem status-failed" role="alert">
          {problem}
        </p>
      )}

      </div>

      <div className="sidebar-foot">
      <div className="sidebar-places">
      <Link href="/room/" className="sidebar-link" aria-current={path.startsWith("/room") ? "page" : undefined}>
        <Users size={16} aria-hidden="true" />
        Rooms
      </Link>
      <Link href="/race/" className="sidebar-link" aria-current={path.startsWith("/race") ? "page" : undefined}>
        <Flag size={16} aria-hidden="true" />
        Races
      </Link>
      <Link href="/evals/" className="sidebar-link" aria-current={path.startsWith("/evals") ? "page" : undefined}>
        <ChartColumn size={16} aria-hidden="true" />
        Evals
      </Link>
      <Link href="/usage/" className="sidebar-link" aria-current={path.startsWith("/usage") ? "page" : undefined}>
        <Gauge size={16} aria-hidden="true" />
        Usage
      </Link>
      <Link href="/settings/" className="sidebar-link" aria-current={path.startsWith("/settings") ? "page" : undefined}>
        <Settings size={16} aria-hidden="true" />
        Settings
      </Link>
      </div>
      <ThemeMenu />
      </div>
    </nav>
  );
}

/** The button that shows and hides the sidebar, at the window's top left whether it shows or
 * not (beside the window's own buttons on the desktop), and the shade behind the drawer. */
export function SidebarToggle() {
  const mac = useIsMac();
  const shows = useSidebarShows();
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // In the terminal, Ctrl+B is the shell's (back a character, tmux's prefix).
      const inTerminal = event.target instanceof Element && event.target.closest(".term-screen");
      const ctrlInTerminal = inTerminal && event.ctrlKey && !event.metaKey;
      if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "b" && !ctrlInTerminal) {
        event.preventDefault();
        toggleSidebar();
      } else if (event.key === "Escape" && document.documentElement.dataset.drawer) {
        event.preventDefault(); // so it doesn't also stop the turn behind the drawer
        closeDrawer();
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
  const what = shows ? "Hide the sidebar" : "Show the sidebar";
  return (
    <>
      <div className="drawer-shade" onClick={closeDrawer} aria-hidden="true" />
      <button className="sidebar-toggle" onClick={toggleSidebar} aria-expanded={shows} aria-label={what} title={`${what} (${shortcut(mac, "B")})`}>
        <PanelLeft size={16} aria-hidden="true" />
      </button>
    </>
  );
}

/** Where a row's name is typed. Enter or leaving the field keeps it, Escape doesn't; an empty
 * name gives back the title from the first prompt. Calls onDone with the name, or null. */
function RenameField({ title, placeholder, onDone }: { title: string; placeholder: string; onDone: (name: string | null) => void }) {
  const [draft, setDraft] = useState(title);
  const done = useRef(false);
  const finish = (name: string | null) => {
    if (done.current) return; // Enter, then the blur it causes
    done.current = true;
    onDone(name !== null && name.trim() === title ? null : name);
  };
  return (
    <input
      className="sidebar-rename"
      value={draft}
      placeholder={placeholder}
      maxLength={80}
      autoFocus
      onFocus={(e) => e.target.select()}
      onChange={(e) => setDraft(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") finish(draft);
        if (e.key === "Escape") finish(null);
      }}
      onBlur={() => finish(draft)}
      aria-label="Session name. Leave it empty to use the first prompt."
    />
  );
}

/** Where a session works: its folder's name, or "chat" for one with no folder. */
function placeOf(session: { workspace: string; chat?: boolean }): string {
  if (session.chat) return "chat";
  return session.workspace.split("/").filter(Boolean).at(-1) ?? session.workspace;
}

function ThemeMenu() {
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState<ThemeChoice>("system");
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // localStorage only exists in the browser.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setChoice(readChoice());
  }, []);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const pick = (next: ThemeChoice) => {
    chooseTheme(next);
    setChoice(next);
  };

  const current = THEMES.find((t) => t.id === choice)?.name ?? "Match system";
  // One row for a theme: its own page and accent colours as a dot, then its name.
  const option = (id: ThemeChoice, name: string, about: string) => (
    <button
      key={id}
      role="radio"
      aria-checked={choice === id}
      className="theme-option"
      title={about}
      onClick={() => pick(id)}
    >
      {id === "system" ? (
        <Monitor size={16} aria-hidden="true" />
      ) : (
        <span className="theme-swatch" data-theme={id} aria-hidden="true" />
      )}
      <span className="theme-name">{name}</span>
      {choice === id && <Check size={14} aria-hidden="true" />}
    </button>
  );

  return (
    <div ref={box} style={{ position: "relative" }}>
      {open && (
        <div role="radiogroup" aria-label="Theme" className="theme-menu glass">
          {option("system", "Match system", "Paper by day, Graphite by night")}
          <p className="theme-heading">Light</p>
          {THEMES.filter((t) => !t.dark).map((t) => option(t.id, t.name, t.about))}
          <p className="theme-heading">Dark</p>
          {THEMES.filter((t) => t.dark).map((t) => option(t.id, t.name, t.about))}
        </div>
      )}
      <button
        className="sidebar-link"
        style={{ width: "100%", border: 0, background: "transparent", font: "inherit", cursor: "pointer", textAlign: "left", color: "var(--ink-2)" }}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Palette size={16} aria-hidden="true" />
        Theme: {current}
      </button>
    </div>
  );
}
