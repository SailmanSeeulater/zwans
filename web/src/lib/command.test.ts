import { describe, expect, it } from "vitest";
import { commandParts, shellCommand, typable, unusual } from "./command";

describe("shellCommand", () => {
  it("takes a one-line shell block, without its prompt", () => {
    expect(shellCommand("bash", "git -C ~/Dev/shop pull\n")).toBe("git -C ~/Dev/shop pull");
    expect(shellCommand("console", "$ npm test\n")).toBe("npm test");
    expect(shellCommand("sh", 'echo "$HOME"')).toBe('echo "$HOME"');
  });
  it("leaves scripts, comments and other languages as code", () => {
    expect(shellCommand("bash", "cd a\nls")).toBeNull();
    expect(shellCommand("bash", "ls \\")).toBeNull();
    expect(shellCommand("bash", "# nothing")).toBeNull();
    expect(shellCommand("python", "print(1)")).toBeNull();
    expect(shellCommand("", "ls")).toBeNull();
  });
});

describe("typable", () => {
  it("refuses what the person couldn't see", () => {
    expect(typable("git pull")).toBe(true);
    expect(typable("echo 'héllo 你好'")).toBe(true);
    for (const hidden of ["a\rb", "a\nb", "a\u202eb", "a\u200bb", "a\u001b[2Kb", "a\u0000", "a\u3164b", "a\u2800b", "a\ufe0fb", "a\u00a0b", "a\u3000b", "", " "]) {
      expect(typable(hidden)).toBe(false);
    }
  });
});

it("points out characters that may not be what they look like", () => {
  expect(unusual("curl example.org")).toEqual([]);
  expect(unusual("\u0441url x \u0441")).toEqual(["\u0441"]);
});

describe("commandParts", () => {
  const kinds = (command: string) => commandParts(command).filter((p) => p.text.trim()).map((p) => [p.kind, p.text.trim()]);
  it("names programs, flags and text", () => {
    expect(kinds("git -C ~/x pull")).toEqual([["program", "git"], ["flag", "-C"], ["plain", "~/x pull"]]);
    expect(kinds('zwans run "fix it"')).toEqual([["program", "zwans"], ["plain", "run"], ["text", '"fix it"']]);
    // zsh runs what follows a #, so it mustn't look like a comment.
    expect(kinds("echo hi # note; touch x").every(([kind]) => kind !== "note")).toBe(true);
    expect(kinds("a && b").map(([k]) => k)).toEqual(["program", "plain", "program"]);
  });
  it("loses nothing", () => {
    for (const c of ["A=1 git x", "echo it's", 'a"b"c', "x --y=z|w", "curl a#b", "echo 'open"]) {
      expect(commandParts(c).map((p) => p.text).join("")).toBe(c);
    }
  });
});
