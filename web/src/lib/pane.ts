/**
 * The pane beside a session's conversation: its tabs, how wide it is and whether it shows.
 * Four tabs are always there (Under the hood, Changes, Activity and Terminal); the others are
 * pages opened to look at beside the conversation, such as the dev server of the project
 * being worked on. All of it is kept in localStorage, so the pane comes back as it was left.
 */

export interface PageTab {
  id: string;
  url: string; // "" for a tab with nothing opened yet
  /** Reloads by itself when the session changes files. */
  live?: boolean;
}

export interface PaneState {
  open: boolean;
  width: number; // pixels
  pages: PageTab[];
  active: string; // one of FIXED_TABS, or a page tab's id
}

export const HOOD = "hood";
export const CHANGES = "changes";
export const ACTIVITY = "activity";
export const TERMINAL = "terminal";
/** The tabs that are always there, in their order. */
export const FIXED_TABS = [HOOD, CHANGES, ACTIVITY, TERMINAL] as const;
export const DEFAULT_WIDTH = 320;
export const MIN_WIDTH = 280;
export const MIN_MAIN = 420; // what the conversation keeps, however far the pane is dragged
export const MAX_PAGES = 8;
const KEY = "zwans-pane";

export const DEFAULT_PANE: PaneState = { open: true, width: DEFAULT_WIDTH, pages: [], active: HOOD };

/** The width nearest `wanted` that leaves the conversation room in a session `total` wide. */
export function clampWidth(wanted: number, total: number): number {
  const most = Math.max(MIN_WIDTH, total - MIN_MAIN);
  return Math.round(Math.min(Math.max(wanted, MIN_WIDTH), most));
}

/** How far past its narrowest the edge has to be pushed for the pane to shut. */
export const SHUT_PAST = 110;

/**
 * What a drag of the pane's edge comes to: the width to show, whether the edge has reached
 * the end of its travel, and whether it's been pushed so far past the narrowest that letting
 * go shuts the pane.
 */
export function dragTo(wanted: number, total: number): { width: number; stopped: boolean; shut: boolean } {
  const width = clampWidth(wanted, total);
  return { width, stopped: Math.round(wanted) !== width, shut: wanted < MIN_WIDTH - SHUT_PAST };
}

/**
 * How far the conversation's column, at most `most` wide and centred, moves to the right when
 * the pane beside it goes. `main` is the conversation's width with the pane there.
 */
export function columnShift(main: number, pane: number, most: number): number {
  const left = (width: number) => (width - Math.min(most, width)) / 2;
  return Math.round(left(main + pane) - left(main));
}

/**
 * What someone typed in the address box as a URL to load, or null when it isn't one.
 * "localhost:3000" and "127.0.0.1:8000/docs" get http, since that's what a dev server
 * speaks; anything else without a scheme gets https. Only http and https load.
 */
export function toUrl(typed: string): string | null {
  const text = typed.trim();
  if (!text || /\s/.test(text)) return null;
  const local = /^(localhost|127\.0\.0\.1|\[::1\]|[^/:]+\.localhost)(:\d+)?(\/|$)/i.test(text);
  const withScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `${local ? "http" : "https"}://${text}`;
  try {
    const url = new URL(withScheme);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    if (!url.hostname.includes(".") && url.hostname !== "localhost" && !url.hostname.startsWith("[")) return null;
    return url.href;
  } catch {
    return null;
  }
}

/** A tab's label: the page's host, and its path when that says more. */
export function tabLabel(url: string): string {
  if (!url) return "New tab";
  try {
    const { host, pathname } = new URL(url);
    return pathname.length > 1 ? `${host}${pathname}` : host;
  } catch {
    return url;
  }
}

/** The same for the tab itself, where there's room for a few letters: a page on this machine
 * goes by its port, which is what tells one from another. */
export function tabName(url: string): string {
  return tabLabel(url).replace(/^(localhost|127\.0\.0\.1)(?=:\d)/, "").replace(/\/$/, "");
}

/** A saved state made safe to use: whatever is missing or malformed falls back to the default. */
export function restore(saved: unknown): PaneState {
  if (typeof saved !== "object" || saved === null) return DEFAULT_PANE;
  const from = saved as Record<string, unknown>;
  const pages = (Array.isArray(from.pages) ? from.pages : [])
    .filter((p): p is PageTab => typeof p?.id === "string" && typeof p?.url === "string")
    .map((p) => (p.live === true ? { id: p.id, url: p.url, live: true } : { id: p.id, url: p.url }))
    .filter((p) => p.url === "" || toUrl(p.url) !== null)
    .slice(0, MAX_PAGES);
  const width = typeof from.width === "number" && Number.isFinite(from.width) ? from.width : DEFAULT_WIDTH;
  const fixed = FIXED_TABS.some((t) => t === from.active) || pages.some((p) => p.id === from.active);
  const active = fixed ? String(from.active) : HOOD;
  return { open: from.open !== false, width: Math.max(MIN_WIDTH, Math.round(width)), pages, active };
}

export function readPane(): PaneState {
  try {
    return restore(JSON.parse(localStorage.getItem(KEY) ?? "null"));
  } catch {
    return DEFAULT_PANE;
  }
}

export function savePane(state: PaneState): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // Private windows and full storage: the pane still works, it just isn't remembered.
  }
}

/** The state with a new empty tab, showing; unchanged once MAX_PAGES are open. */
export function withNewPage(state: PaneState, id: string, url = "", live = false): PaneState {
  if (state.pages.length >= MAX_PAGES) return state;
  const page: PageTab = live ? { id, url, live } : { id, url };
  return { ...state, open: true, pages: [...state.pages, page], active: id };
}

/** The state without a tab. Closing the one showing shows its neighbour. */
export function withoutPage(state: PaneState, id: string): PaneState {
  const at = state.pages.findIndex((p) => p.id === id);
  if (at < 0) return state;
  const pages = state.pages.filter((p) => p.id !== id);
  const active = state.active !== id ? state.active : (pages[at] ?? pages[at - 1])?.id ?? HOOD;
  return { ...state, pages, active };
}
