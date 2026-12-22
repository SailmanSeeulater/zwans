/**
 * The themes. The choice lives in localStorage; "system" follows the system's light and
 * dark mode with the two plain themes. layout.tsx runs THEME_SCRIPT before the first paint,
 * so a page never flashes the wrong colors. Each theme's colors are in app/globals.css.
 */
import { lessMotion } from "./prefs";

export const THEMES = [
  { id: "paper", name: "Paper", about: "Light and plain", dark: false },
  { id: "chalk", name: "Chalk", about: "White, with ink for an accent", dark: false },
  { id: "lagoon", name: "Lagoon", about: "White, teal accent", dark: false },
  { id: "orchid", name: "Orchid", about: "White, violet accent", dark: false },
  { id: "ember", name: "Ember", about: "White, burnt orange accent", dark: false },
  { id: "fern", name: "Fern", about: "White, green accent", dark: false },
  { id: "sand", name: "Sand", about: "Warm cream, terracotta accent", dark: false },
  { id: "mint", name: "Mint", about: "Pale green, deep green accent", dark: false },
  { id: "lilac", name: "Lilac", about: "Pale violet, indigo accent", dark: false },
  { id: "sky", name: "Sky", about: "Pale blue, navy accent", dark: false },
  { id: "blush", name: "Blush", about: "Pale rose, wine accent", dark: false },
  { id: "graphite", name: "Graphite", about: "Dark and plain", dark: true },
  { id: "slate", name: "Blue Slate", about: "Cool blue-grey glass", dark: true },
  { id: "mustard", name: "Mustard Charcoal", about: "Warm charcoal, mustard accent", dark: true },
] as const;

export type ThemeId = (typeof THEMES)[number]["id"];
export type ThemeChoice = ThemeId | "system";

export const THEME_KEY = "zwans-theme";
/** Said when the choice changes, so everything showing it agrees, wherever it was made. */
export const THEME_EVENT = "zwans:theme";
const IDS: readonly string[] = THEMES.map((theme) => theme.id);

export function readChoice(): ThemeChoice {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved && (saved === "system" || IDS.includes(saved))) return saved as ThemeChoice;
  } catch {
    // Storage can be blocked; the default is fine.
  }
  return "system";
}

export function resolve(choice: ThemeChoice): ThemeId {
  if (choice !== "system") return choice;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "graphite" : "paper";
}

export function chooseTheme(choice: ThemeChoice) {
  try {
    localStorage.setItem(THEME_KEY, choice);
  } catch {
    // Still applies for this page.
  }
  document.documentElement.dataset.theme = resolve(choice);
  window.dispatchEvent(new Event(THEME_EVENT));
}

/** Tries a theme on without choosing it; null puts the chosen one back. */
export function tryTheme(choice: ThemeChoice | null) {
  document.documentElement.dataset.theme = resolve(choice ?? readChoice());
}

let spreads = 0;

/**
 * Makes a change of colours spread over the page in a circle from where it was asked for
 * (shell.css). `change` must have reached the page by the time it returns, so React state
 * goes through flushSync. Where a browser can't do it, or motion is reduced, it just happens.
 */
export function spreadFrom(at: { x: number; y: number }, change: () => void) {
  if (typeof document.startViewTransition !== "function" || lessMotion()) {
    change();
    return;
  }
  const root = document.documentElement;
  const mine = ++spreads;
  // As far as the furthest corner, so the circle ends when the page is covered.
  const far = Math.hypot(Math.max(at.x, window.innerWidth - at.x), Math.max(at.y, window.innerHeight - at.y));
  root.style.setProperty("--spread-x", `${at.x}px`);
  root.style.setProperty("--spread-y", `${at.y}px`);
  root.style.setProperty("--spread-r", `${Math.ceil(far)}px`);
  root.dataset.spreading = "";
  const transition = document.startViewTransition(change);
  transition.ready.catch(() => {}); // another choice cut it short; the change itself still lands
  transition.finished
    .catch(() => {})
    .finally(() => {
      if (mine === spreads) delete root.dataset.spreading;
    });
}

/** Where a press landed, or the middle of the control when it was the keyboard. */
export function pressedAt(event: { clientX: number; clientY: number; detail: number; currentTarget: Element }): { x: number; y: number } {
  if (event.detail > 0) return { x: event.clientX, y: event.clientY };
  const box = event.currentTarget.getBoundingClientRect();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** Runs in <head> before anything paints. Kept tiny and dependency-free. It also marks the
 * desktop app (data-desktop), whose window buttons sit over the sidebar: by its bridge, or by
 * Electron in the user agent, so the room for them is left even without the bridge. */
export const THEME_SCRIPT = `(function(){var d=document.documentElement,c="system";try{c=localStorage.getItem("${THEME_KEY}")||"system"}catch(e){}
function a(){var t=c;if(t==="system"||${JSON.stringify(IDS)}.indexOf(t)<0){t=matchMedia("(prefers-color-scheme: dark)").matches?"graphite":"paper"}d.dataset.theme=t}
a();matchMedia("(prefers-color-scheme: dark)").addEventListener("change",function(){try{c=localStorage.getItem("${THEME_KEY}")||"system"}catch(e){}a()});
if(window.zwansDesktop||navigator.userAgent.indexOf(" Electron/")>=0){d.dataset.desktop="1"}})();`;
