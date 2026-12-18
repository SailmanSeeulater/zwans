import type { SavedSession } from "./api";

/** A folder you've worked in, as the home screen lists it. */
export interface RecentFolder {
  path: string;
  id: string; // of the latest session there
  title: string; // its title
  when: string; // when that session last changed
}

type Session = Pick<SavedSession, "id" | "workspace" | "title" | "updated_at" | "chat">;

/** The folders the saved sessions worked in, latest first, each once. Chats have no folder,
 * and the demo's is a temporary copy nobody goes back to. */
export function recentFolders(saved: readonly Session[] | null | undefined): RecentFolder[] {
  const seen = new Map<string, RecentFolder>();
  const latestFirst = [...(saved ?? [])].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  for (const s of latestFirst) {
    if (s.chat || !s.workspace || s.workspace.includes("zwans-demo-") || seen.has(s.workspace)) continue;
    seen.set(s.workspace, { path: s.workspace, id: s.id, title: s.title, when: s.updated_at });
  }
  return [...seen.values()];
}

/** A path with the home folder as ~, as a shell shows it. */
export function tilde(path: string): string {
  return path.replace(/^\/(?:Users|home)\/[^/]+(?=\/|$)/, "~");
}

/** A path's last part: the folder's own name. */
export function leaf(path: string): string {
  return path.replace(/\/+$/, "").split("/").pop() || path;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A day as you'd say it: today, yesterday, Dec 12, or Dec 12, 2025 for another year. */
export function dayLabel(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((midnight(now) - midnight(then)) / 86_400_000);
  if (days === 0) return "today";
  if (days === 1) return "yesterday";
  const day = `${MONTHS[then.getMonth()]} ${then.getDate()}`;
  return then.getFullYear() === now.getFullYear() ? day : `${day}, ${then.getFullYear()}`;
}
