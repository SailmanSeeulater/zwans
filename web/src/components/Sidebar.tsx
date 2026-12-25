"use client";

import { ArrowDown, ArrowUp, ChartColumn, Check, Download, Ellipsis, Flag, Command, Gauge, Monitor, PanelLeft, Pencil, Pin, PinOff, Plus, Search, Settings, Trash2, Upload, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { api, ApiError, download, type ImportResult, type SavedSession, type SessionList, type SessionStatus } from "@/lib/api";
import { shortcut, useIsMac } from "@/lib/platform";
import { arrange, finishedUnseen } from "@/lib/sessions";
import { closeDrawer, sayNeeds, toggleSidebar } from "@/lib/sidebar";
import { chooseTheme, fadeTo, THEMES, type ThemeChoice } from "@/lib/theme";
import { SESSION_CHANGED } from "@/lib/signals";
import { radioKeys } from "./Actions";
import { Arrived, Burst } from "./Impact";
import { useApi, useHasToken } from "./useApi";
import { useEdgeLight, useNeeds, useScrolledAway, useSidebarShows, useSliding, useThemeChoice } from "./useSidebar";
import { StatusDot, ZMark } from "./Working";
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
  done: boolean; // finished while you were elsewhere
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
  const nav = useRef<HTMLElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const onScreen = path.startsWith("/session") ? currentId : null;

  // What each listing changes about the last one: which sessions finished out of sight.
  const [seen, setSeen] = useState<{ data: SessionList | null; onScreen: string | null; ran: Map<string, boolean>; done: Set<string> }>({
    data: null,
    onScreen: null,
    ran: new Map(),
    done: new Set(),
  });
  if (data && (seen.data !== data || seen.onScreen !== onScreen)) {
    const ran = new Map(data.live.map((s) => [s.id, s.running]));
    setSeen({ data, onScreen, ran, done: finishedUnseen(seen.ran, data.live, onScreen, seen.done) });
  }

  // In a narrow window the sidebar is a drawer: it closes once it has taken you somewhere.
  useEffect(() => closeDrawer(), [path, currentId]);
  useEffect(() => {
    window.addEventListener(SESSION_CHANGED, reload);
    return () => window.removeEventListener(SESSION_CHANGED, reload);
  }, [reload]);
  // An export whose folder isn't on this machine, waiting for one to be chosen.
  const [placing, setPlacing] = useState<{ data: unknown; workspace: string } | null>(null);

  const shown = arrange(data, query, RECENT);
  const waiting = [
    ...(data?.live ?? []).filter((s) => livenessOf(s) === "waiting" && s.id !== onScreen),
    ...(data?.saved ?? []).filter((s) => s.waiting && !s.live), // a scheduled run's, not opened yet
  ];
  const working = (data?.live ?? []).filter((s) => livenessOf(s) === "working").length;
  useEffect(() => sayNeeds(waiting.length), [waiting.length]);
  const away = useScrolledAway(list, waiting.map((s) => s.id).join(" "));
  useSliding(list, query);
  const { light, plate } = useEdgeLight(nav, list);

  const statusOf = new Map((data?.live ?? []).map((s) => [s.id, s]));
  const fromStatus = (s: SessionStatus): Row => ({
    id: s.id,
    title: s.title || (s.chat ? "New chat" : "New session"),
    sub: `${s.waiting_for.length ? "needs you · " : s.running ? "working · " : seen.done.has(s.id) ? "finished · " : ""}${placeOf(s)}`,
    live: true,
    pinned: Boolean(s.pinned),
    named: false,
    waiting: s.waiting_for.length,
    state: livenessOf(s),
    done: seen.done.has(s.id),
  });
  const fromSaved = (s: SavedSession): Row => {
    const status = statusOf.get(s.id);
    const row = status ? fromStatus(status) : null;
    return {
      id: s.id,
      title: s.title || "(no prompt)",
      sub: row?.sub ?? (s.waiting ? `needs you · ${placeOf(s)}` : `${placeOf(s)} · ${s.turns} ${s.turns === 1 ? "turn" : "turns"}`),
      live: Boolean(status),
      pinned: s.pinned,
      named: s.named,
      waiting: row?.waiting ?? (s.waiting ? 1 : 0),
      state: row?.state ?? (s.waiting ? "waiting" : null),
      done: row?.done ?? false,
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

  // The button a row's actions came from, for the keyboard to go back to once they've gone.
  const backTo = (id: string) =>
    requestAnimationFrame(() => {
      if (document.activeElement && document.activeElement !== document.body) return;
      list.current?.querySelector<HTMLElement>(`[data-slide="${CSS.escape(id)}"] .sidebar-more`)?.focus({ preventScroll: true });
    });

  // Every action folds the row's actions away again.
  const act = (id: string, action: () => void) => {
    setActing(null);
    action();
    backTo(id);
  };

  // Escape backs out of the nearest thing open here, and doesn't also stop a turn.
  const backOut = (event: React.KeyboardEvent, id: string) => {
    if (event.key !== "Escape" || (acting !== id && asking !== id)) return;
    event.preventDefault();
    setActing(null);
    setAsking(null);
    backTo(id);
  };

  const row = (r: Row, extra = "") => {
    const current = onScreen === r.id;
    const link = {
      className: "sidebar-link",
      "data-at": r.id,
      "aria-current": current ? ("page" as const) : undefined,
    };
    const body = (
      <>
        {/* Outside the title, which cuts off whatever leaves it. */}
        {r.done && (
          <Arrived.Provider value={true}>
            <span className="sidebar-burst">
              <Burst />
            </span>
          </Arrived.Provider>
        )}
        <span className="sidebar-words">
          <span className="sidebar-title">
            {r.state === "working" ? (
              <span className="sidebar-mark">
                <ZMark size={11} />
              </span>
            ) : r.done ? (
              <span className="sidebar-mark sidebar-done">
                <Check size={12} strokeWidth={3} aria-hidden="true" />
              </span>
            ) : (
              r.state && <StatusDot state={r.state} />
            )}
            {r.title}
          </span>
          <span className="sidebar-sub">{r.sub}</span>
        </span>
        {r.waiting > 0 && (
          <span className="sidebar-badge" aria-label={`${r.waiting} waiting`}>
            {r.waiting}
          </span>
        )}
      </>
    );
    return (
      <div
        key={r.id}
        className={`sidebar-row ${extra}`}
        data-slide={r.id}
        data-asking={asking === r.id || undefined}
        data-needs={(r.state === "waiting" && !current) || undefined}
        onKeyDown={(e) => backOut(e, r.id)}
      >
        {editing === r.id ? (
          <RenameField
            title={r.named ? r.title : ""}
            placeholder={r.title}
            onDone={(name) => {
              setEditing(null);
              if (name !== null) void mark(r.id, { name }, "rename it");
              backTo(r.id);
            }}
          />
        ) : r.live ? (
          <Link
            {...link}
            href={`/session/?id=${encodeURIComponent(r.id)}`}
            onDoubleClick={(e) => {
              e.preventDefault();
              setEditing(r.id);
            }}
          >
            {body}
          </Link>
        ) : (
          <button {...link} onClick={() => void resume(r.id)} onDoubleClick={() => setEditing(r.id)} title="Resume this session">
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
              onClick={() => act(r.id, () => void mark(r.id, { pinned: !r.pinned }, r.pinned ? "unpin it" : "pin it"))}
              aria-label={`${r.pinned ? "Unpin" : "Pin"} ${r.title}`}
              title={r.pinned ? "Unpin" : "Pin to the top"}
            >
              {r.pinned ? <PinOff size={13} aria-hidden="true" /> : <Pin size={13} aria-hidden="true" />}
              {r.pinned ? "Unpin" : "Pin"}
            </button>
            <button
              className="sidebar-action"
              onClick={() => act(r.id, () => setEditing(r.id))}
              aria-label={`Rename ${r.title}`}
              title="Rename"
            >
              <Pencil size={13} aria-hidden="true" />
              Rename
            </button>
            <button
              className="sidebar-action"
              onClick={() => act(r.id, () => void exportSession(r.id))}
              aria-label={`Export ${r.title}`}
              title="Export: save this session as a JSON file, to import here or on another machine. Keys and tokens are masked."
            >
              <Download size={13} aria-hidden="true" />
              Export
            </button>
            <button
              className="sidebar-action sidebar-delete"
              onClick={() => act(r.id, () => setAsking(r.id))}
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

  // One flat list, so a session that's pinned, opened or finished is the same row moved, not a
  // new one: it slides to its new place, and keeps the keyboard's focus. A heading's name
  // starts with a dash, which no session's does.
  const heading = (name: string, extra = "") => (
    <p key={`-${name}`} data-slide={`-${name}`} className={`sidebar-heading ${extra}`}>
      {name}
    </p>
  );
  const rows: ReactNode[] = shown.found
    ? [
        <p key="-found" data-slide="-found" className="sidebar-heading" role="status">
          {shown.found.length ? `${shown.found.length} found` : "No session matches"}
        </p>,
        ...shown.found.map((s) => row(fromSaved(s))),
      ]
    : [
        shown.pinned.length > 0 && heading("Pinned"),
        ...shown.pinned.map((s) => row(fromSaved(s))),
        shown.open.length > 0 && heading("Open"),
        ...shown.open.map((s) => row(fromStatus(s))),
        shown.recent.length > 0 && heading("Recent", "sidebar-recent"),
        ...shown.recent.map((s) => row(fromSaved(s), "sidebar-recent")),
      ];
  const place = (href: string, name: string, icon: ReactNode) => (
    <Link href={href} className="sidebar-link" data-at={href} aria-current={path.startsWith(href.slice(0, -1)) ? "page" : undefined}>
      {icon}
      {name}
    </Link>
  );

  return (
    <nav ref={nav} className="sidebar glass" aria-label="Zwans">
      <span ref={plate} className="sidebar-plate" aria-hidden="true" />
      <span ref={light} className="sidebar-light" aria-hidden="true" />
      <div className="sidebar-brand">
        Zwans
        {working > 0 && (
          <span className="sidebar-brand-mark" title={`${working} working`}>
            <ZMark size={12} />
          </span>
        )}
      </div>
      <div className="sidebar-top">
      <Link href="/" className="sidebar-link" data-at="/" data-icon="plus" aria-current={path === "/" ? "page" : undefined}>
        <Plus size={16} aria-hidden="true" />
        New session
      </Link>
      <button className="sidebar-link sidebar-quiet" onClick={() => window.dispatchEvent(new Event("zwans:palette"))} title="Search sessions, views and commands">
        <Command size={16} aria-hidden="true" />
        Commands
        <span className="kbd">{shortcut(mac, "K")}</span>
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
              if (e.key === "ArrowDown") {
                e.preventDefault();
                list.current?.querySelector<HTMLElement>(".sidebar-row .sidebar-link")?.focus();
              }
            }}
            placeholder="Find a session"
            aria-label="Find a session by its title, folder or model"
          />
        </label>
      )}
      </div>

      <div className="sidebar-scroll" ref={list}>
      {rows}
      <button
        className="sidebar-link sidebar-quiet sidebar-recent"
        data-slide="-import"
        data-icon="up"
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
      {away && (
        <Link className="sidebar-away" data-up={away.up || undefined} href={`/session/?id=${encodeURIComponent(away.name)}`}>
          {away.up ? <ArrowUp size={13} aria-hidden="true" /> : <ArrowDown size={13} aria-hidden="true" />}
          <span className="sidebar-title">{waiting.find((s) => s.id === away.name)?.title || "A session"}</span>
          needs you
        </Link>
      )}
      </div>

      <div className="sidebar-foot">
      <div className="sidebar-places">
        {place("/room/", "Rooms", <Users size={16} aria-hidden="true" />)}
        {place("/race/", "Races", <Flag size={16} aria-hidden="true" />)}
        {place("/evals/", "Evals", <ChartColumn size={16} aria-hidden="true" />)}
        {place("/usage/", "Usage", <Gauge size={16} aria-hidden="true" />)}
        {place("/settings/", "Settings", <Settings size={16} aria-hidden="true" />)}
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
  const waiting = useNeeds();
  const what = shows ? "Hide the sidebar" : `Show the sidebar${waiting ? `: ${waiting} ${waiting === 1 ? "session needs" : "sessions need"} you` : ""}`;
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
  const choice = useThemeChoice();
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus({ preventScroll: false });
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent) {
        if (event.key !== "Escape") return;
        event.preventDefault(); // so it doesn't also stop a turn
        box.current?.querySelector<HTMLElement>("[aria-expanded]")?.focus();
      } else if (box.current?.contains(event.target as Node)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const current = THEMES.find((t) => t.id === choice)?.name ?? "Match system";
  // One row for a theme: its own page and accent colours as a dot, then its name.
  const option = (id: ThemeChoice, name: string, about: string) => (
    <button
      key={id}
      role="radio"
      aria-checked={choice === id}
      tabIndex={choice === id ? 0 : -1}
      className="theme-option"
      title={about}
      onClick={() => fadeTo(() => flushSync(() => chooseTheme(id)))}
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
    <div ref={box} className="theme-box">
      {open && (
        <div role="radiogroup" aria-label="Theme" className="theme-menu glass" onKeyDown={radioKeys}>
          {option("system", "Match system", "Paper by day, Graphite by night")}
          <p className="theme-heading">Light</p>
          {THEMES.filter((t) => !t.dark).map((t) => option(t.id, t.name, t.about))}
          <p className="theme-heading">Dark</p>
          {THEMES.filter((t) => t.dark).map((t) => option(t.id, t.name, t.about))}
        </div>
      )}
      <button className="sidebar-link sidebar-quiet" aria-expanded={open} aria-label={`Theme: ${current}`} onClick={() => setOpen(!open)}>
        {/* With no theme named, it's drawn in the page's own colours, accent and all. */}
        <span className="theme-swatch" aria-hidden="true" />
        <span key={current} className="theme-now">
          {current}
        </span>
      </button>
    </div>
  );
}
