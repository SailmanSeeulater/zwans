/**
 * Whether the sidebar shows. It sits beside the page, and hiding it is remembered, in any
 * window with room for both: one tiled to half a laptop's screen has it (half of 1440 is 720,
 * which leaves the page 484px, about what the smallest window gives it). In a narrower window
 * it's a drawer over the page: closed until asked for, and closed again once something in it
 * is chosen.
 *
 * Both live on <html> as data attributes (data-sidebar="hidden", data-drawer="open"), which
 * the stylesheet reads: the first is there before anything paints, so nothing jumps.
 */
export const NARROW = 719; // px; the stylesheet's drawer rules use the same width
const KEY = "zwans-sidebar";
export const EVENT = "zwans:sidebar";

export function isNarrow(): boolean {
  return window.matchMedia(`(max-width: ${NARROW}px)`).matches;
}

export function sidebarShows(): boolean {
  const { sidebar, drawer } = document.documentElement.dataset;
  return isNarrow() ? drawer === "open" : sidebar !== "hidden";
}

function announce() {
  window.dispatchEvent(new Event(EVENT));
}

export function toggleSidebar() {
  const data = document.documentElement.dataset;
  if (isNarrow()) {
    if (data.drawer === "open") delete data.drawer;
    else data.drawer = "open";
  } else {
    const hide = data.sidebar !== "hidden";
    if (hide) data.sidebar = "hidden";
    else delete data.sidebar;
    try {
      localStorage.setItem(KEY, hide ? "hidden" : "shown");
    } catch {
      // Still applies to this page.
    }
  }
  announce();
}

export function closeDrawer() {
  if (document.documentElement.dataset.drawer === undefined) return;
  delete document.documentElement.dataset.drawer;
  announce();
}

/** Says how many sessions wait for an answer, other than the one on screen, so the sidebar's
 * button can carry it while the sidebar is away (data-needs). */
export function sayNeeds(count: number) {
  const data = document.documentElement.dataset;
  if ((data.needs ?? "0") === String(count)) return;
  if (count) data.needs = String(count);
  else delete data.needs;
  announce();
}

export function needs(): number {
  return Number(document.documentElement.dataset.needs ?? 0);
}

/** Runs in <head> before anything paints. */
export const SIDEBAR_SCRIPT = `(function(){try{if(localStorage.getItem("${KEY}")==="hidden"){document.documentElement.dataset.sidebar="hidden"}}catch(e){}})();`;
