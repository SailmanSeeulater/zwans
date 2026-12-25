import type { SavedSession, SessionList, SessionStatus } from "./api";

/** The sidebar's sessions: pinned ones first, then the open ones, then the latest few. While
 * something is typed in its search box, only `found` is shown: every saved session that matches. */
export interface Arranged {
  pinned: SavedSession[];
  open: SessionStatus[];
  recent: SavedSession[];
  found: SavedSession[] | null;
}

export function arrange(list: SessionList | null | undefined, query: string, recentCount: number): Arranged {
  const saved = list?.saved ?? [];
  const pinned = saved.filter((s) => s.pinned);
  const pins = new Set(pinned.map((s) => s.id));
  const rest = saved.filter((s) => !s.live && !s.pinned);
  return {
    pinned,
    open: (list?.live ?? []).filter((s) => !pins.has(s.id)),
    // Those that need an answer first, so an old one isn't cut off the end of the list.
    recent: [...rest.filter((s) => s.waiting), ...rest.filter((s) => !s.waiting)].slice(0, recentCount),
    found: words(query).length ? saved.filter((s) => matches(s, query)) : null,
  };
}

/** Whether every word typed is in the session's title, its folder or its model, in any case. */
export function matches(session: Pick<SavedSession, "title" | "workspace" | "model" | "chat">, query: string): boolean {
  const text = `${session.title} ${session.chat ? "chat" : session.workspace} ${session.model}`.toLowerCase();
  return words(query).every((w) => text.includes(w));
}

function words(query: string): string[] {
  return query.toLowerCase().split(/\s+/).filter(Boolean);
}

/** Which open sessions have finished a turn since you last had them on screen. `ran` is
 * whether each was running at the last look. One is dropped once you go to it, or it starts
 * again, or it closes. */
export function finishedUnseen(
  ran: ReadonlyMap<string, boolean>,
  live: Pick<SessionStatus, "id" | "running">[],
  current: string | null,
  before: ReadonlySet<string>,
): Set<string> {
  return new Set(live.filter((s) => !s.running && s.id !== current && (before.has(s.id) || ran.get(s.id))).map((s) => s.id));
}

/** How well something answers a search: lower is better, and `at` is which of the label's
 * letters did it. */
export interface Hit {
  score: number;
  at: number[];
}

/** Matches every word typed against a label or, failing that, the group it's in and the rest
 * of what's said about it. A word can also be some of a label's letters in order ("stg" finds
 * Settings), if they start a word and sit close together. Null when any word isn't there. */
export function hit(query: string, label: string, group = "", rest = ""): Hit | null {
  const text = label.toLowerCase();
  const found: Hit = { score: 0, at: [] };
  for (const word of words(query)) {
    // One or two letters are in nearly every description, so those only count in a name.
    const said = word.length > 2 && rest.toLowerCase().includes(word);
    const one =
      inLabel(word, text) ?? (group.toLowerCase().includes(word) ? { score: 3, at: [] } : said ? { score: 4, at: [] } : letters(word, text));
    if (!one) return null;
    found.score += one.score;
    found.at.push(...one.at);
  }
  return { score: found.score, at: [...new Set(found.at)].sort((a, b) => a - b) };
}

const startsWord = (text: string, i: number) => i === 0 || !/[\p{L}\p{N}]/u.test(text[i - 1]!);
const run = (from: number, length: number) => Array.from({ length }, (_, i) => from + i);

function inLabel(word: string, text: string): Hit | null {
  const first = text.indexOf(word);
  if (first < 0) return null;
  for (let i = first; i >= 0; i = text.indexOf(word, i + 1)) {
    if (startsWord(text, i)) return { score: i === 0 ? 0 : 1, at: run(i, word.length) };
  }
  return { score: 2, at: run(first, word.length) };
}

function letters(word: string, text: string): Hit | null {
  if (word.length < 2) return null;
  for (let from = text.indexOf(word[0]!); from >= 0; from = text.indexOf(word[0]!, from + 1)) {
    if (!startsWord(text, from)) continue;
    const at = [from];
    while (at.length < word.length) {
      const next = text.indexOf(word[at.length]!, at.at(-1)! + 1);
      if (next < 0) break;
      at.push(next);
    }
    if (at.length === word.length && at.at(-1)! - from < word.length * 3) return { score: 6, at };
  }
  return null;
}
