"use client";

import { useSyncExternalStore } from "react";
import { EVENT, NARROW, sidebarShows } from "@/lib/sidebar";

/** Whether the sidebar shows, kept up with the button, the shortcut and the window's width. */
export function useSidebarShows(): boolean {
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia(`(max-width: ${NARROW}px)`);
      window.addEventListener(EVENT, changed);
      media.addEventListener("change", changed);
      return () => {
        window.removeEventListener(EVENT, changed);
        media.removeEventListener("change", changed);
      };
    },
    sidebarShows,
    () => true,
  );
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
