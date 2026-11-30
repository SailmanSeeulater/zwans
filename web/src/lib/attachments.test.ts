import { describe, expect, it } from "vitest";
import {
  attachProblem,
  changesFrom,
  describeAttachment,
  describeUndo,
  formatSize,
  imageSource,
  kindOf,
  MAX_FILES,
  MAX_IMAGES,
  sendsAsImage,
  type Attachment,
} from "./attachments";

const image = (n: number): Attachment => ({ key: `i${n}`, name: `${n}.png`, kind: "image", size: 10, image: { data: "", url: "" } });
const file = (n: number): Attachment => ({ key: `f${n}`, name: `${n}.pdf`, kind: "pdf", size: 10, upload: { path: "", how: "saved" } });

describe("attachProblem", () => {
  it("takes images the API takes as images, up to their limits", () => {
    expect(attachProblem({ name: "shot.png", type: "image/png", size: 1000 }, [])).toBeNull();
    expect(attachProblem({ name: "big.jpg", type: "image/jpeg", size: 4_000_000 }, [])).toBe(
      "big.jpg is 4 MB; images can be at most 3.75 MB.",
    );
    const five = Array.from({ length: MAX_IMAGES }, (_, n) => image(n));
    expect(attachProblem({ name: "x.gif", type: "image/gif", size: 10 }, five)).toMatch(/at most 5 images/);
  });

  it("takes any other file up to 100 MB and ten a message", () => {
    expect(attachProblem({ name: "a.svg", type: "image/svg+xml", size: 10 }, [])).toBeNull(); // goes as text
    expect(attachProblem({ name: "talk.mp4", type: "video/mp4", size: 80_000_000 }, [])).toBeNull();
    expect(attachProblem({ name: "huge.mov", type: "video/quicktime", size: 250_000_000 }, [])).toMatch(
      /^huge.mov is 250 MB; files can be at most 100 MB\./,
    );
    expect(attachProblem({ name: "empty.txt", type: "text/plain", size: 0 }, [])).toBe("empty.txt is empty.");
    const ten = Array.from({ length: MAX_FILES }, (_, n) => file(n));
    expect(attachProblem({ name: "one-more.csv", type: "text/csv", size: 5 }, ten)).toMatch(/at most 10 files/);
    // Images and files are counted apart.
    expect(attachProblem({ name: "shot.png", type: "image/png", size: 5 }, ten)).toBeNull();
  });
});

describe("kindOf", () => {
  it("guesses a file's kind from its name, then its type", () => {
    expect(kindOf({ name: "Report.PDF", type: "" })).toBe("pdf");
    expect(kindOf({ name: "sales.xlsx", type: "" })).toBe("data");
    expect(kindOf({ name: "letter.docx", type: "" })).toBe("document");
    expect(kindOf({ name: "site.tar.gz", type: "application/gzip" })).toBe("archive");
    expect(kindOf({ name: "voice", type: "audio/mpeg" })).toBe("audio");
    expect(kindOf({ name: "clip.mov", type: "video/quicktime" })).toBe("video");
    expect(kindOf({ name: "main.rs", type: "" })).toBe("text");
    expect(kindOf({ name: "config", type: "application/json" })).toBe("text");
    expect(kindOf({ name: "firmware.bin", type: "application/octet-stream" })).toBe("other");
  });

  it("sends only the API's image types as images", () => {
    expect(sendsAsImage({ type: "image/webp" })).toBe(true);
    expect(sendsAsImage({ type: "image/heic" })).toBe(false); // uploaded as a file instead
  });
});

describe("formatSize and describeAttachment", () => {
  it("says sizes and how a file goes", () => {
    expect([formatSize(532), formatSize(48_200), formatSize(3_240_000), formatSize(42_000_000)]).toEqual([
      "532 B",
      "48 KB",
      "3.2 MB",
      "42 MB",
    ]);
    expect(describeAttachment({ kind: "pdf", size: 1_200_000 })).toBe("PDF · 1.2 MB");
    expect(describeAttachment({ kind: "text", size: 900, upload: { path: "", how: "inline" } })).toBe(
      "Text · 900 B · sent in the message",
    );
  });
});

describe("imageSource", () => {
  it("shows pictures inside the reply, asks before the web, and finds the rest in the workspace", () => {
    expect(imageSource("data:image/png;base64,iVBOR")).toEqual({ kind: "inline", url: "data:image/png;base64,iVBOR" });
    expect(imageSource("https://example.com/a.png?x=1")).toEqual({
      kind: "remote",
      url: "https://example.com/a.png?x=1",
      host: "example.com",
    });
    expect(imageSource("./charts/sales%202024.png?v=2")).toEqual({ kind: "workspace", path: "charts/sales 2024.png" });
    expect(imageSource("/Users/me/project/plot.png")).toEqual({ kind: "workspace", path: "/Users/me/project/plot.png" });
  });

  it("shows nothing for other schemes or an SVG data: URL", () => {
    for (const src of ["javascript:alert(1)", "file:///etc/passwd", "data:image/svg+xml;base64,PHN2Zz4=", "//evil.example/x.png", "", undefined]) {
      expect(imageSource(src)).toBeNull();
    }
  });
});

describe("changesFrom", () => {
  const turns = [
    { turn: 3, prompt: "c", changes: [{ status: "changed" as const, path: "a.py" }] },
    {
      turn: 2,
      prompt: "b",
      changes: [
        { status: "added" as const, path: "a.py" },
        { status: "added" as const, path: "b.py" },
      ],
    },
    { turn: 1, prompt: "a", changes: [{ status: "changed" as const, path: "old.py" }] },
  ];

  it("lists each file once, as the earliest undone turn changed it", () => {
    expect(changesFrom(turns, 2)).toEqual([
      { status: "added", path: "a.py" },
      { status: "added", path: "b.py" },
    ]);
    expect(changesFrom(turns, 3)).toEqual([{ status: "changed", path: "a.py" }]);
  });
});

describe("describeUndo", () => {
  it("says what was removed and what was restored", () => {
    expect(
      describeUndo([
        { status: "deleted", path: "new.md" },
        { status: "changed", path: "calc.py" },
      ]),
    ).toBe("Removed new.md, which was new; restored calc.py.");
    expect(describeUndo([])).toBe("No files had changed since then.");
  });
});
