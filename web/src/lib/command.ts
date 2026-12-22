/** Shell commands shown for the person to run: which code blocks are one, whether it's safe
 * to put in their terminal, and its parts, for tinting. */

const SHELLS = new Set(["bash", "sh", "shell", "zsh", "console", "terminal"]);
export const MAX_COMMAND = 2_000; // the server refuses a longer one (server/terminal.py)

/** The command in a fenced block, when that's all it holds: one line in a shell's language.
 * A leading prompt ("$ ") isn't part of it. */
export function shellCommand(language: string, code: string): string | null {
  if (!SHELLS.has(language.toLowerCase())) return null;
  const line = code.replace(/\n+$/, "");
  if (!line.trim() || line.includes("\n") || line.trimEnd().endsWith("\\")) return null;
  const command = line.trim().replace(/^[$❯%]\s+/, "");
  return command.startsWith("#") ? null : command;
}

/** Whether a command can go in the person's terminal: what they see must be all there is, so
 * nothing with characters that don't show (control codes, zero-width and direction marks). */
export function typable(command: string): boolean {
  return command.trim().length > 0 && command.length <= MAX_COMMAND && !UNSEEN.test(command);
}

/** Control characters and direction marks, characters drawn as nothing, and any space but the
 * plain one. The server checks the same (server/terminal.py, shows). */
const UNSEEN = /[\p{C}\p{Default_Ignorable_Code_Point}\u2800]|(?! )\p{Z}/u;

/** The characters in a command outside plain ASCII, once each. Most are honest, as in a
 * file's name; but the Cyrillic "с" in "сurl" looks just like the "c" it isn't. */
export function unusual(command: string): string[] {
  return [...new Set(command.match(/[^\x00-\x7f]/gu) ?? [])];
}

export type PartKind = "program" | "flag" | "text" | "plain";
export interface Part {
  kind: PartKind;
  text: string;
}

const PIECES = /(\s+)|("(?:[^"\\]|\\.)*"|'[^']*')|([^\s"']+)/g;
const JOINS = new Set(["|", "||", "&&", ";", "&"]);

/** The command in parts. Joined back together they are the command exactly. */
export function commandParts(command: string): Part[] {
  const parts: Part[] = [];
  const add = (kind: PartKind, text: string) => {
    const last = parts.at(-1);
    if (last?.kind === kind && kind === "plain") last.text += text;
    else parts.push({ kind, text });
  };
  let first = true; // the next word names a program
  let end = 0;
  for (const match of command.matchAll(PIECES)) {
    if (match.index > end) add("plain", command.slice(end, match.index)); // a lone quote
    end = match.index + match[0].length;
    const [whole, space, quoted, word] = match;
    const joined = match.index > 0 && !/\s/.test(command[match.index - 1] ?? "");
    if (space) add("plain", space);
    else if (quoted) {
      add("text", quoted);
      first = false;
    } else if (word && JOINS.has(word)) {
      add("plain", word);
      first = true;
    } else if (word && first && !/^\w+=/.test(word)) {
      add("program", word);
      first = false;
    } else add(word?.startsWith("-") && !joined ? "flag" : "plain", whole);
  }
  if (end < command.length) add("plain", command.slice(end));
  return parts;
}
