import { describe, expect, it } from "vitest";
import { commandParts, shellCommand, typable } from "./command";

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
    for (const hidden of ["a\rb", "a\nb", "a\u202eb", "a\u200bb", "a\u001b[2Kb", "a\u0000", "", " "]) {
      expect(typable(hidden)).toBe(false);
    }
  });
});

describe("commandParts", () => {
  const kinds = (command: string) => commandParts(command).filter((p) => p.text.trim()).map((p) => [p.kind, p.text.trim()]);
  it("names programs, flags, text and notes", () => {
    expect(kinds("git -C ~/x pull")).toEqual([["program", "git"], ["flag", "-C"], ["plain", "~/x pull"]]);
    expect(kinds('zwans run "fix it" # go')).toEqual([["program", "zwans"], ["plain", "run"], ["text", '"fix it"'], ["note", "# go"]]);
    expect(kinds("a && b").map(([k]) => k)).toEqual(["program", "plain", "program"]);
  });
  it("loses nothing", () => {
    for (const c of ["A=1 git x", "echo it's", 'a"b"c', "x --y=z|w", "curl a#b", "echo 'open"]) {
      expect(commandParts(c).map((p) => p.text).join("")).toBe(c);
    }
  });
});
