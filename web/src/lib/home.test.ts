import { describe, expect, it } from "vitest";
import { dayLabel, leaf, recentFolders, tilde } from "./home";

describe("recentFolders", () => {
  const session = (workspace: string, updated_at: string, title = "t", chat = false) => ({ id: title, workspace, updated_at, title, chat });

  it("lists each folder once, latest first, with its latest session's title", () => {
    const saved = [
      session("/a", "2026-12-01T10:00:00", "older in a"),
      session("/b", "2026-12-10T10:00:00", "in b"),
      session("/a", "2026-12-17T10:00:00", "latest in a"),
    ];
    expect(recentFolders(saved)).toEqual([
      { path: "/a", id: "latest in a", title: "latest in a", when: "2026-12-17T10:00:00" },
      { path: "/b", id: "in b", title: "in b", when: "2026-12-10T10:00:00" },
    ]);
  });

  it("leaves out chats and the demo's copy", () => {
    const saved = [
      session("", "2026-12-17T10:00:00", "a chat", true),
      session("/tmp/zwans-demo-x1/calc", "2026-12-16T10:00:00"),
      session("/a", "2026-12-01T10:00:00"),
    ];
    expect(recentFolders(saved).map((f) => f.path)).toEqual(["/a"]);
  });

  it("is empty before the sessions have loaded", () => {
    expect(recentFolders(undefined)).toEqual([]);
  });
});

describe("tilde and leaf", () => {
  it("shortens the home folder", () => {
    expect(tilde("/Users/sam/Dev/zwans")).toBe("~/Dev/zwans");
    expect(tilde("/home/sam")).toBe("~");
    expect(tilde("/private/tmp/x")).toBe("/private/tmp/x");
    expect(tilde("/Users")).toBe("/Users");
  });
  it("names a folder by its last part", () => {
    expect(leaf("/Users/sam/Dev/zwans")).toBe("zwans");
    expect(leaf("/Users/sam/Dev/zwans/")).toBe("zwans");
    expect(leaf("/")).toBe("/");
  });
});

describe("dayLabel", () => {
  const now = new Date(2026, 11, 18, 9, 0);
  const at = (y: number, m: number, d: number, h = 12) => new Date(y, m, d, h).toISOString();

  it("says today and yesterday by the calendar, not by hours", () => {
    expect(dayLabel(at(2026, 11, 18, 0), now)).toBe("today");
    expect(dayLabel(at(2026, 11, 17, 23), now)).toBe("yesterday");
  });
  it("gives the date for anything earlier, with the year when it's another one", () => {
    expect(dayLabel(at(2026, 11, 12), now)).toBe("Dec 12");
    expect(dayLabel(at(2025, 10, 30), now)).toBe("Nov 30, 2025");
  });
  it("is empty for something that isn't a date", () => {
    expect(dayLabel("soon", now)).toBe("");
  });
});
