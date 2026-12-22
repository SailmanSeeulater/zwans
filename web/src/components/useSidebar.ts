"use client";

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { lessMotion } from "@/lib/prefs";
import { EVENT, NARROW, needs, sidebarShows } from "@/lib/sidebar";
import { chooseTheme, readChoice, THEME_EVENT, THEME_KEY, type ThemeChoice, type ThemeId } from "@/lib/theme";

function onSidebar(changed: () => void) {
  const media = window.matchMedia(`(max-width: ${NARROW}px)`);
  window.addEventListener(EVENT, changed);
  media.addEventListener("change", changed);
  return () => {
    window.removeEventListener(EVENT, changed);
    media.removeEventListener("change", changed);
  };
}

/** Whether the sidebar shows, kept up with the button, the shortcut and the window's width. */
export function useSidebarShows(): boolean {
  return useSyncExternalStore(onSidebar, sidebarShows, () => true);
}

/** How many sessions wait for an answer, other than the one on screen. */
export function useNeeds(): number {
  return useSyncExternalStore(onSidebar, needs, () => 0);
}

/** Whether a media query matches; false until the page has mounted. */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", changed);
      return () => media.removeEventListener("change", changed);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

function onTheme(changed: () => void) {
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  // Another tab chose one: this tab takes it on too, as it does the other preferences.
  const onStorage = (event: StorageEvent) => {
    if (event.key === THEME_KEY) chooseTheme(readChoice());
  };
  window.addEventListener(THEME_EVENT, changed);
  window.addEventListener("storage", onStorage);
  dark.addEventListener("change", changed);
  return () => {
    window.removeEventListener(THEME_EVENT, changed);
    window.removeEventListener("storage", onStorage);
    dark.removeEventListener("change", changed);
  };
}

/** The theme that's chosen, the same everywhere it's shown. */
export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(onTheme, readChoice, () => "system");
}

/** The theme on the page: the chosen one or, for "system", what the system makes it. */
export function useThemeShown(): ThemeId {
  return useSyncExternalStore(onTheme, () => document.documentElement.dataset.theme as ThemeId, () => "paper");
}

const GLIDE = "cubic-bezier(0.2, 0.8, 0.2, 1)";

/** Rows ([data-slide], named by it) slide to a new place in the list, and one that's new comes
 * in from the side. `quiet` is what makes a change instant instead: a search as it's typed. */
export function useSliding(list: RefObject<HTMLElement | null>, quiet: string) {
  const last = useRef<{ tops: Map<string, number>; quiet: string } | null>(null);
  useLayoutEffect(() => {
    const rows = [...(list.current?.querySelectorAll<HTMLElement>("[data-slide]") ?? [])];
    // offsetTop is where a row belongs, whatever a slide still running says it looks like.
    const tops = new Map(rows.map((row) => [row.dataset.slide!, row.offsetTop]));
    const before = last.current;
    last.current = { tops, quiet };
    const sessions = (of: Map<string, number>) => [...of.keys()].some((key) => !key.startsWith("-"));
    if (!before || before.quiet !== quiet || !sessions(before.tops) || lessMotion()) return;
    // How far most rows went, making room: one that went further or the other way passed them.
    const shifts = rows.flatMap((row) => before.tops.has(row.dataset.slide!) ? [before.tops.get(row.dataset.slide!)! - row.offsetTop] : []);
    const usual = shifts.sort((a, b) => a - b)[Math.floor(shifts.length / 2)] ?? 0;
    for (const row of rows) {
      const from = before.tops.get(row.dataset.slide!);
      const top = row.offsetTop;
      if (from === undefined) {
        row.animate([{ opacity: 0, transform: "translateX(-14px)" }, {}], { duration: 420, easing: GLIDE });
      } else if (from !== top) {
        // Added to one still running, so a second move carries on from where the row is.
        row.animate([{ transform: `translateY(${from - top}px)` }, { transform: "none" }], { duration: 420, easing: GLIDE, composite: "add" });
        if (Math.abs(from - top - usual) > row.offsetHeight * 1.5) {
          const over = { zIndex: 1, background: "var(--base)", boxShadow: "0 4px 14px var(--shadow)" };
          row.animate([over, { ...over, offset: 0.7 }, { zIndex: 1 }], { duration: 480 });
        }
      }
    }
  });
}

/**
 * The light on the sidebar's edge, beside the page you're on. When that changes it runs along
 * the edge to the next one, and the highlight goes with it. The highlight is only lent for the
 * trip: at rest it's the link's own background, so scrolling can't leave it behind.
 */
export function useEdgeLight(nav: RefObject<HTMLElement | null>, scroller: RefObject<HTMLElement | null>) {
  const light = useRef<HTMLSpanElement>(null);
  const plate = useRef<HTMLSpanElement>(null);
  const last = useRef<{ at: string; y: number; h: number; w: number } | null>(null);
  const trip = useRef<Animation | null>(null);

  const place = useRef(() => {
    const [bar, box, line, back] = [nav.current, scroller.current, light.current, plate.current];
    if (!bar || !box || !line || !back) return;
    const link = bar.querySelector<HTMLElement>('.sidebar-link[aria-current="page"]');
    const at = link?.dataset.at;
    if (!link || !at || !link.offsetHeight) {
      line.style.opacity = "0";
      return;
    }
    const from = last.current;
    const moved = from !== null && from.at !== at;
    if (moved && box.contains(link)) link.scrollIntoView({ block: "nearest" });
    // Measured by offsets rather than on screen, which a row that's sliding would throw off.
    let y = 0;
    for (let part: HTMLElement | null = link; part && part !== bar; part = part.offsetParent as HTMLElement | null) y += part.offsetTop;
    let h = link.offsetHeight;
    if (box.contains(link)) {
      const end = Math.min(y - box.scrollTop + h, box.offsetTop + box.offsetHeight);
      y = Math.max(y - box.scrollTop, box.offsetTop);
      h = end - y;
    }
    line.style.opacity = h > 8 ? "1" : "0";
    if (h <= 8) return;
    const put = (top: number, tall: number) => `translateY(${top}px) scaleY(${tall / 100})`;
    line.style.transform = put(y, h);
    const w = link.offsetWidth; // a row in the list is a little wider, by its scrollbar's room
    last.current = { at, y, h, w };
    if (!moved || lessMotion()) return;
    // It stretches over the whole way before its tail follows.
    const top = Math.min(from.y, y);
    line.animate(
      [
        { transform: put(from.y, from.h), easing: "cubic-bezier(0.4, 0, 0.8, 0.6)" },
        { transform: put(top, Math.max(from.y + from.h, y + h) - top), offset: 0.4, easing: GLIDE },
        { transform: put(y, h) },
      ],
      { duration: 520 },
    );
    trip.current?.cancel();
    bar.dataset.travel = "";
    const going = back.animate(
      [
        { transform: `translateY(${from.y}px)`, height: `${from.h}px`, width: `${from.w}px`, opacity: 1 },
        { transform: `translateY(${y}px)`, height: `${h}px`, width: `${w}px`, opacity: 1 },
      ],
      { duration: 380, easing: GLIDE },
    );
    trip.current = going;
    going.onfinish = () => {
      if (trip.current === going) delete bar.dataset.travel;
    };
  });

  useLayoutEffect(() => place.current());
  useEffect(() => {
    const [bar, box] = [nav.current, scroller.current];
    if (!bar || !box) return;
    const follow = () => place.current();
    const sizes = new ResizeObserver(follow);
    sizes.observe(bar);
    sizes.observe(box);
    box.addEventListener("scroll", follow, { passive: true });
    return () => {
      sizes.disconnect();
      box.removeEventListener("scroll", follow);
    };
  }, [nav, scroller]);

  return { light, plate };
}

/** Which of these rows (their data-slide names, joined by spaces) has scrolled out of the
 * list, and which way; null when all of them show. */
export function useScrolledAway(list: RefObject<HTMLElement | null>, names: string): { name: string; up: boolean } | null {
  const [away, setAway] = useState<{ name: string; up: boolean } | null>(null);
  useEffect(() => {
    const box = list.current;
    if (!box || !names) return;
    const hidden = new Map<string, boolean>();
    const watcher = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const name = (entry.target as HTMLElement).dataset.slide!;
          if (entry.isIntersecting) hidden.delete(name);
          else hidden.set(name, entry.boundingClientRect.top < (entry.rootBounds?.top ?? 0));
        }
        const first = hidden.entries().next().value;
        setAway(first ? { name: first[0], up: first[1] } : null);
      },
      { root: box, threshold: 0.5 },
    );
    for (const name of names.split(" ")) {
      const row = box.querySelector(`[data-slide="${CSS.escape(name)}"]`);
      if (row) watcher.observe(row);
    }
    return () => watcher.disconnect();
  }, [list, names]);
  return away && names.split(" ").includes(away.name) ? away : null;
}
