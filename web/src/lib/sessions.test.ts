import { describe, expect, it } from "vitest";
import type { SavedSession, SessionList, SessionStatus } from "./api";
import { arrange, finishedUnseen, hit, matches } from "./sessions";

function saved(id: string, more: Partial<SavedSession> = {}): SavedSession {
  return {
    id,
    title: `Session ${id}`,
    named: false,
    pinned: false,
    workspace: `/Users/me/Dev/${id}`,
    model: "claude-haiku-5-5",
    turns: 1,
    updated_at: "2026-11-22T10:00:00",
    dollars: 0,
    live: false,
    ...more,
  };
}

const status = (id: string) => ({ type: "status", id, title: `Session ${id}` }) as unknown as SessionStatus;

describe("arrange", () => {
  const list: SessionList = {
    live: [status("a"), status("b")],
    saved: [saved("a", { live: true, pinned: true }), saved("c", { pinned: true }), saved("b", { live: true }), saved("d"), saved("e")],
  };

  it("puts pinned sessions first, open or not, and leaves them out of the other lists", () => {
    const shown = arrange(list, "", 6);
    expect(shown.pinned.map((s) => s.id)).toEqual(["a", "c"]);
    expect(shown.open.map((s) => s.id)).toEqual(["b"]);
    expect(shown.recent.map((s) => s.id)).toEqual(["d", "e"]);
    expect(shown.found).toBeNull();
  });

  it("keeps only the latest few as recent", () => {
    expect(arrange(list, "", 1).recent.map((s) => s.id)).toEqual(["d"]);
    // One that needs an answer comes first, however old.
    const waits = { ...list, saved: list.saved.map((s) => ({ ...s, waiting: s.id === "e" })) };
    expect(arrange(waits, "", 1).recent.map((s) => s.id)).toEqual(["e"]);
  });

  it("searches every saved session while something is typed", () => {
    expect(arrange(list, "  ", 6).found).toBeNull();
    expect(arrange(list, "session", 1).found?.map((s) => s.id)).toEqual(["a", "c", "b", "d", "e"]);
  });
});

describe("matches", () => {
  const session = saved("parser", { title: "Fix the CSV parser", model: "ollama/qwen3-coder:30b" });

  it("needs every word, in the title, folder or model, in any case", () => {
    expect(matches(session, "csv FIX")).toBe(true);
    expect(matches(session, "parser qwen3")).toBe(true);
    expect(matches(session, "csv tests")).toBe(false);
  });

  it("finds a chat by the word chat, not by its placeholder folder", () => {
    const chat = saved("x", { chat: true, workspace: "/Users/me/.zwans/chats/x" });
    expect(matches(chat, "chat")).toBe(true);
    expect(matches(chat, "zwans")).toBe(false);
  });
});

describe("finishedUnseen", () => {
  const live = (id: string, running: boolean) => ({ id, running });

  it("keeps a session that stopped while you were elsewhere, until you go to it", () => {
    const first = finishedUnseen(new Map([["a", true], ["b", true], ["c", false]]), [live("a", false), live("b", true), live("c", false)], null, new Set());
    expect([...first]).toEqual(["a"]);
    const later = finishedUnseen(new Map([["a", false]]), [live("a", false)], "c", first);
    expect([...later]).toEqual(["a"]);
    expect(finishedUnseen(new Map(), [live("a", false)], "a", later).size).toBe(0);
  });

  it("says nothing of the one on screen, one that started again, or one that closed", () => {
    expect(finishedUnseen(new Map([["a", true]]), [live("a", false)], "a", new Set()).size).toBe(0);
    expect(finishedUnseen(new Map(), [live("a", true)], null, new Set(["a", "gone"])).size).toBe(0);
  });
});

describe("hit", () => {
  const marked = (query: string, label: string) => hit(query, label)?.at.map((i) => label[i]).join("");

  it("finds a word at the start of the label before one inside it, and that before the hint", () => {
    const scores = [hit("set", "Settings"), hit("set", "Find a set"), hit("set", "Reset"), hit("set", "Usage", "Set"), hit("set", "Usage", "", "a set")];
    expect(scores.map((h) => h!.score)).toEqual([0, 1, 2, 3, 4]);
  });

  it("says which letters matched", () => {
    expect(hit("run", "Eval runs")?.at).toEqual([5, 6, 7]);
    expect(marked("stg", "Settings")).toBe("Stg");
    expect(marked("ev ru", "Eval runs")).toBe("Evru");
  });

  it("needs every word, and close letters", () => {
    expect(hit("eval zebra", "Eval runs")).toBeNull();
    expect(hit("sx", "Some very long title about a box")).toBeNull();
    expect(hit("se", "Rooms", "", "Several models")).toBeNull();
    expect(hit("", "Anything")).toEqual({ score: 0, at: [] });
  });
});
