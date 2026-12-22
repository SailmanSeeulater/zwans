"use client";

import { ChartColumn, CircleHelp, Flag, Gauge, Grid3x3, House, Keyboard, MessageCircle, MessageSquare, Palette as PaletteIcon, Play, ScanSearch, Search, Settings, Trophy, Undo2, Users } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { api, rememberFirstPrompt, type DemoInfo, type SessionList, type SessionStatus } from "@/lib/api";
import { shortcut, useIsMac } from "@/lib/platform";
import { hit } from "@/lib/sessions";
import { chooseTheme, spreadFrom, THEMES, tryTheme, type ThemeChoice } from "@/lib/theme";
import { livenessOf } from "@/lib/working";
import { TABS } from "./inspector/Inspector";
import { useApi, useHasToken } from "./useApi";
import { StatusDot, ZMark } from "./Working";

interface Command {
  group: string;
  label: string;
  hint?: string;
  icon: ReactNode;
  when?: "searched" | "idle"; // only once something is typed, or only before
  theme?: ThemeChoice; // tried on while it's the one picked out
  stays?: boolean; // the palette stays open after it
  run: () => void | Promise<void>;
}

const ICON = { size: 15, "aria-hidden": true } as const;

/** The last listing, so the palette opens with the sessions in it rather than a moment later. */
let lastSessions: SessionList | null = null;

/** Draft 07: every place and action in one searchable list. ⌘K anywhere, or the sidebar. */
export function Palette() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        setOpen((o) => !o);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("zwans:palette", onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("zwans:palette", onOpen);
    };
  }, []);

  return open ? <Dialog close={() => setOpen(false)} /> : null;
}

/** The open palette. It mounts fresh each time, so the search starts empty. */
function Dialog({ close }: { close: () => void }) {
  const mac = useIsMac();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [moved, setMoved] = useState(false); // picked by hand since the last letter typed
  const [problem, setProblem] = useState<string | null>(null);
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const hasToken = useHasToken();
  const { data } = useApi<SessionList>(hasToken ? "/api/sessions" : null);
  const [opened] = useState(lastSessions);
  const sessions = data ?? opened;
  useEffect(() => {
    if (data) lastSessions = data;
  }, [data]);
  const list = useRef<HTMLUListElement>(null);
  const mouse = useRef({ x: -1, y: -1 });

  useEffect(() => {
    const restore = document.activeElement as HTMLElement | null;
    return () => restore?.focus?.();
  }, []);

  const sessionId = path.startsWith("/session") ? params.get("id") : null;

  const commands = useMemo<Command[]>(() => {
    const go = (href: string) => () => router.push(href);
    const list: Command[] = [];
    // What's stuck without you comes before anything else.
    for (const s of sessions?.live ?? []) {
      if (livenessOf(s) !== "waiting" || s.id === sessionId) continue;
      list.push({
        group: "Needs you",
        label: s.title || (s.chat ? "New chat" : "New session"),
        hint: s.chat ? "Chat, no folder" : folderOf(s.workspace),
        icon: <StatusDot state="waiting" />,
        run: go(`/session/?id=${encodeURIComponent(s.id)}`),
      });
    }
    if (sessionId) {
      for (const t of TABS) {
        list.push({
          group: "Inspect this session",
          label: t.name,
          hint: t.about,
          icon: <ScanSearch {...ICON} />,
          run: go(`/session/?id=${encodeURIComponent(sessionId)}&tab=${t.id}`),
        });
      }
      list.push({ group: "Inspect this session", label: "Back to the conversation", icon: <Undo2 {...ICON} />, run: go(`/session/?id=${encodeURIComponent(sessionId)}`) });
    }
    list.push(
      { group: "Go to", label: "New session", hint: "Start a task in a folder", icon: <House {...ICON} />, run: go("/") },
      { group: "Go to", label: "Rooms", hint: "Several models talk a topic over", icon: <Users {...ICON} />, run: go("/room/") },
      { group: "Go to", label: "Races", hint: "One task, several models at once", icon: <Flag {...ICON} />, run: go("/race/") },
      { group: "Go to", label: "Eval runs", hint: "Every report in evals/reports", icon: <ChartColumn {...ICON} />, run: go("/evals/") },
      { group: "Go to", label: "Task matrix", hint: "Tasks × configs, pass counts", icon: <Grid3x3 {...ICON} />, run: go("/evals/matrix/") },
      { group: "Go to", label: "Leaderboard", hint: "Pass rate against cost", icon: <Trophy {...ICON} />, run: go("/evals/leaderboard/") },
      { group: "Go to", label: "Usage", hint: "Tokens and cost over time", icon: <Gauge {...ICON} />, run: go("/usage/") },
      { group: "Go to", label: "Settings", hint: "Theme, accent, text, notifications", icon: <Settings {...ICON} />, run: go("/settings/") },
    );
    for (const s of sessions?.live ?? []) {
      const state = livenessOf(s);
      if (state === "waiting" && s.id !== sessionId) continue; // it's at the top
      list.push({
        group: "Open sessions",
        label: s.title || (s.chat ? "New chat" : "New session"),
        hint: s.chat ? "Chat, no folder" : folderOf(s.workspace),
        icon: state === "working" ? <ZMark size={13} /> : <StatusDot state={state} />,
        run: go(`/session/?id=${encodeURIComponent(s.id)}`),
      });
    }
    // Every saved session can be found by typing; the latest eight show before anything is.
    (sessions?.saved ?? []).filter((x) => !x.live).forEach((s, i) => {
      list.push({
        group: s.pinned ? "Pinned" : "Resume",
        label: s.title || "(no prompt)",
        hint: s.chat ? "Chat, no folder" : folderOf(s.workspace),
        icon: <MessageSquare {...ICON} />,
        when: i >= 8 ? "searched" : undefined,
        run: async () => {
          await api<SessionStatus>(`/api/sessions/${encodeURIComponent(s.id)}/open`, { method: "POST" });
          router.push(`/session/?id=${encodeURIComponent(s.id)}`);
        },
      });
    });
    list.push(
      {
        group: "Start",
        label: "New chat",
        hint: "No folder, no tools",
        icon: <MessageCircle {...ICON} />,
        run: async () => {
          const status = await api<SessionStatus>("/api/sessions", { method: "POST", body: JSON.stringify({ chat: true }) });
          router.push(`/session/?id=${encodeURIComponent(status.id)}`);
        },
      },
      {
        group: "Start",
        label: "Start the demo",
        hint: "A scripted session: real tools, no API calls",
        icon: <Play {...ICON} />,
        run: async () => {
          const [info, status] = await Promise.all([
            api<DemoInfo>("/api/demo"),
            api<SessionStatus>("/api/sessions", { method: "POST", body: JSON.stringify({ demo: true, mode: "ask" }) }),
          ]);
          if (info.prompts[0]) rememberFirstPrompt(status.id, info.prompts[0]);
          router.push(`/session/?id=${encodeURIComponent(status.id)}`);
        },
      },
      {
        group: "Theme",
        label: "Change the theme",
        hint: "Try each one on with the arrow keys",
        icon: <PaletteIcon {...ICON} />,
        when: "idle",
        stays: true,
        run: () => {
          setQuery("theme ");
          setActive(0);
        },
      },
    );
    const theme = (id: ThemeChoice, label: string, hint: string): Command => ({
      group: "Theme",
      label,
      hint,
      icon: id === "system" ? <PaletteIcon {...ICON} /> : <span className="theme-swatch" data-theme={id} />,
      when: "searched",
      theme: id,
      run: () => chooseTheme(id),
    });
    list.push(theme("system", "Match system", "Paper by day, Graphite by night"));
    for (const t of THEMES) list.push(theme(t.id, t.name, t.about));
    list.push(
      { group: "Help", label: "Wtf is Zwans", hint: "What it is, what it has, its tools", icon: <CircleHelp {...ICON} />, run: go("/about/") },
      {
        group: "Help",
        label: "Keyboard shortcuts",
        hint: "Or press ? anywhere",
        icon: <Keyboard {...ICON} />,
        run: () => void window.dispatchEvent(new Event("zwans:shortcuts")),
      },
    );
    return list;
  }, [router, sessionId, sessions]);

  // The best answers first, and each group where its best one is.
  const shown = useMemo(() => {
    if (!query.trim()) return commands.filter((c) => c.when !== "searched").map((command) => ({ command, at: [] as number[] }));
    const found = commands.flatMap((command) => {
      const match = command.when === "idle" ? null : hit(query, command.label, command.group, command.hint);
      return match ? [{ command, ...match }] : [];
    });
    const groups = new Map<string, typeof found>();
    for (const one of found.sort((a, b) => a.score - b.score)) {
      groups.set(one.command.group, [...(groups.get(one.command.group) ?? []), one]);
    }
    return [...groups.values()].flat();
  }, [commands, query]);
  const picked = shown[active]?.command;

  // The one picked out by the keyboard stays in sight, its group's name with it.
  useLayoutEffect(() => {
    const item = list.current?.querySelector('[aria-selected="true"]');
    if (active === 0) list.current?.scrollTo({ top: 0 });
    else item?.scrollIntoView({ block: "nearest" });
  }, [active, shown]);

  // A theme is tried on once it's been picked by hand, not while typing runs past it.
  const trying = moved ? (picked?.theme ?? null) : null;
  useEffect(() => {
    if (!trying) return;
    tryTheme(trying);
    return () => tryTheme(null);
  }, [trying]);

  const move = (step: number) => {
    if (!shown.length) return;
    setMoved(true);
    setActive((a) => (a + step + shown.length) % shown.length);
  };

  const run = async (command: Command | undefined, at?: { x: number; y: number }) => {
    if (!command) return;
    if (command.theme) {
      const box = list.current?.querySelector('[aria-selected="true"]')?.getBoundingClientRect();
      spreadFrom(at ?? { x: (box?.x ?? 0) + 24, y: (box?.y ?? 0) + 18 }, () =>
        flushSync(() => {
          chooseTheme(command.theme!);
          close();
        }),
      );
      return;
    }
    try {
      await command.run();
      if (!command.stays) close();
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="palette-backdrop" data-palette-open onMouseDown={() => close()}>
      <div
        className="palette glass"
        role="dialog"
        aria-modal="true"
        aria-label="Search and commands"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="palette-search">
          <Search size={16} aria-hidden="true" />
          <input
            autoFocus
            value={query}
            placeholder="Search sessions, views and commands"
            aria-label="Search"
            role="combobox"
            aria-expanded="true"
            autoComplete="off"
            spellCheck={false}
            aria-controls="palette-list"
            aria-activedescendant={shown[active] ? `palette-${active}` : undefined}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
              setMoved(false);
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return; // Enter there picks a character
              if (e.key === "ArrowDown" || (e.ctrlKey && e.key === "n")) {
                e.preventDefault();
                move(1);
              } else if (e.key === "ArrowUp" || (e.ctrlKey && e.key === "p")) {
                e.preventDefault();
                move(-1);
              } else if (e.key === "Tab") {
                e.preventDefault(); // the page behind isn't there to go to
                move(e.shiftKey ? -1 : 1);
              } else if (e.key === "Enter") {
                e.preventDefault();
                void run(picked);
              } else if (e.key === "Escape") {
                e.preventDefault();
                close();
              }
            }}
          />
          <span className="kbd">esc</span>
        </div>
        {problem && <div className="notice notice-bad palette-problem" role="alert">{problem}</div>}
        <p className="sr-only" role="status">
          {query.trim() ? `${shown.length} found` : ""}
        </p>
        {/* A press in the list leaves the keyboard in the search. */}
        <ul ref={list} id="palette-list" role="listbox" aria-label="Results" className="palette-list" onMouseDown={(e) => e.preventDefault()}>
          {shown.length === 0 && (
            <li className="palette-empty">
              <ZMark size={18} mood="done" />
              Nothing for “{query.trim()}”
            </li>
          )}
          {shown.map(({ command: c, at }, i) => {
            const heading = c.group !== shown[i - 1]?.command.group ? c.group : null;
            return (
              <li key={`${c.group}-${c.label}-${i}`} role="presentation">
                {heading && <div className="palette-group">{heading}</div>}
                <div
                  id={`palette-${i}`}
                  role="option"
                  aria-selected={i === active}
                  className="palette-item"
                  onMouseMove={(e) => {
                    // Scrolling moves the list under a still mouse, which isn't choosing.
                    const still = mouse.current.x === e.screenX && mouse.current.y === e.screenY;
                    const first = mouse.current.x < 0;
                    mouse.current = { x: e.screenX, y: e.screenY };
                    if (still || first || i === active) return;
                    setMoved(true);
                    setActive(i);
                  }}
                  onClick={(e) => void run(c, { x: e.clientX, y: e.clientY })}
                >
                  <span className="palette-icon" aria-hidden="true">
                    {c.icon}
                  </span>
                  <span className="palette-label">
                    <Marked text={c.label} at={at} />
                  </span>
                  {c.hint && <span className="palette-hint">{c.hint}</span>}
                  <span className="palette-enter" aria-hidden="true">
                    ↵
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
        <div className="palette-foot">
          <span>
            <span className="kbd">↑↓</span> move
          </span>
          <span>
            <span className="kbd">↵</span> {picked?.theme ? "keep it" : "run"}
          </span>
          <span>
            <span className="kbd">{shortcut(mac, "K")}</span> anywhere
          </span>
        </div>
      </div>
    </div>
  );
}

/** A label with the letters that answered the search picked out, neighbours as one. */
function Marked({ text, at }: { text: string; at: number[] }) {
  if (!at.length) return text;
  const parts: ReactNode[] = [];
  let end = 0;
  for (let i = 0; i < at.length; i++) {
    const from = at[i]!;
    while (at[i + 1] === at[i]! + 1) i++;
    parts.push(text.slice(end, from), <mark key={from}>{text.slice(from, at[i]! + 1)}</mark>);
    end = at[i]! + 1;
  }
  return [...parts, text.slice(end)];
}

/** A folder by its last two names, which tell it apart; the whole path is mostly your home. */
function folderOf(path: string): string {
  return path.split("/").filter(Boolean).slice(-2).join("/");
}
