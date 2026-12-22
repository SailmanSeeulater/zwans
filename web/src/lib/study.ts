/** The Study tool's calls, for people: what each step was, in a line (src/zwans/tools/study.py). */
import type { ToolCall } from "./events";

export const STUDY_TOOL = "Study";

export interface StudyStep {
  label: string;
  /** The step's one line. */
  line: string;
  /** What opens under it: questions, or the explanation in Markdown. */
  questions: string[];
  text: string;
  source: string;
}

const said = (call: ToolCall, key: string) => (typeof call.args[key] === "string" ? (call.args[key] as string).trim() : "");

/** A step that has its own card, or null for one shown as any other call: keeping a guide,
 * which shows it as a diff to approve, and a step that failed. */
export function studyStep(call: ToolCall): StudyStep | null {
  if (call.name !== STUDY_TOOL) return null;
  if (call.result?.isError) {
    // Being sent back to do more isn't something going wrong.
    const [first, ...rest] = call.args.action === "finish" ? call.result.content.split("\n").filter((l) => l.startsWith("- ")) : [];
    if (!first) return null;
    return { label: "Not yet", line: first.slice(2), questions: [], text: [first, ...rest].join("\n"), source: "" };
  }
  const questions = Array.isArray(call.args.questions) ? call.args.questions.filter((q): q is string => typeof q === "string") : [];
  const none = { questions: [], text: "", source: "" };
  switch (call.args.action) {
    case "start":
      return { ...none, label: "Learning", line: said(call, "topic"), questions };
    case "ask":
      return { ...none, label: "New questions", line: questions[0] ?? "", questions };
    case "note":
      return { ...none, label: "Learned", line: said(call, "finding"), source: said(call, "source"), text: said(call, "finding") };
    case "finish": {
      const parts: [string, string][] = [["", "summary"], ["How to use it", "use"], ["Watch out for", "pitfalls"], ["What was tried", "checked"], ["Still unsure", "unsure"]];
      const text = parts.flatMap(([title, key]) => (said(call, key) ? [`${title ? `**${title}**\n\n` : ""}${said(call, key)}`] : [])).join("\n\n");
      return { ...none, label: "Understood", line: said(call, "summary").split("\n")[0] ?? "", text };
    }
    case "read":
      return { ...none, label: "Recalled", line: said(call, "topic"), text: "" };
    default:
      return null;
  }
}

/** Where a source is, short enough for a chip: its site, or for GitHub the repository. */
export function sourceName(source: string): string {
  try {
    const url = new URL(source);
    const host = url.hostname.replace(/^www\./, "");
    const [owner, repo] = url.pathname.split("/").filter(Boolean);
    return host === "github.com" && owner && repo ? `${owner}/${repo}` : host;
  } catch {
    return source.split("/").at(-1) || source;
  }
}

/** A source's address when it's one to open: only the web's, since a model wrote it. */
export function sourceLink(source: string): string | null {
  return /^https?:\/\/[^\s]+$/i.test(source) ? source : null;
}
