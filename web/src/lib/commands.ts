/**
 * Slash commands typed in a session's message box: /loop works until a check passes,
 * /budget shows or sets the spending cap, /plan and /go plan first and then carry it out,
 * /compact summarizes the older messages now, /btw asks a side question that isn't added to
 * the conversation, /agent works as one of the agent types,
 * /undo and /redo take back the last turn and bring it back, /fork starts a new session from
 * this one, and commands from Markdown files in
 * .zwans/commands (the project's) or ~/.zwans/commands (yours) send their text.
 * Everything else goes to the model as typed.
 */
import type { CustomCommandInfo } from "./api";
import type { RawEvent } from "./events";

export interface SlashCommand {
  name: string;
  args: string;
  about: string;
  example: string;
  /** Where a command from a file came from; none for Zwans's own. */
  scope?: "project" | "user";
  /** A file's command that loops until this passes. */
  check?: string;
  /** How a file's command runs, from its header: its agent, model, or a subagent. */
  runs?: string;
}

/** Commands from files, in the shape the menu shows. */
export function fromFiles(commands: CustomCommandInfo[] | undefined): SlashCommand[] {
  return (commands ?? []).map((c) => ({
    name: c.name,
    args: c.args,
    about: c.description,
    example: `/${c.name}`,
    scope: c.scope === "zwans" ? undefined : c.scope,
    check: c.check || undefined,
    runs: runsAs(c),
  }));
}

/** How a file's command runs, from its header: "as reviewer, on claude-haiku-5-5", "by a
 * subagent". Undefined for a plain one. */
export function runsAs(c: Pick<CustomCommandInfo, "agent" | "model" | "subagent">): string | undefined {
  const parts = [];
  if (c.subagent) parts.push("by a subagent");
  if (c.agent) parts.push(`as ${c.agent}`);
  if (c.model) parts.push(`on ${c.model}`);
  return parts.length ? parts.join(", ") : undefined;
}

export const COMMANDS: SlashCommand[] = [
  {
    name: "loop",
    args: "[rounds] [fresh] until <check> [task]",
    about: "Keep working until a check passes, sending the model what fails; fresh starts each round with a clean conversation",
    example: "/loop until pytest -q",
  },
  {
    name: "budget",
    args: "[dollars | off]",
    about: "Show the spending cap, or set one; turns stop when it's spent",
    example: "/budget 2",
  },
  {
    name: "plan",
    args: "[task | off]",
    about: "Plan first: Zwans looks and proposes, and nothing changes until /go",
    example: "/plan add a cache to the API",
  },
  {
    name: "go",
    args: "",
    about: "Carry out the plan: plan mode goes off",
    example: "/go",
  },
  {
    name: "compact",
    args: "",
    about: "Summarize the older messages now, to free up context",
    example: "/compact",
  },
  {
    name: "btw",
    args: "<question>",
    about: "Ask a side question: answered from the conversation, not added to it, even while Zwans works",
    example: "/btw why did you pick that file?",
  },
  {
    name: "agent",
    args: "[name | off]",
    about: "Work as one of the agent types: its instructions, tools and model",
    example: "/agent reviewer",
  },
  {
    name: "undo",
    args: "",
    about: "Undo the last turn: its file changes and its messages",
    example: "/undo",
  },
  {
    name: "redo",
    args: "",
    about: "Bring back what the last undo took: files and messages",
    example: "/redo",
  },
  {
    name: "fork",
    args: "[turn] [--keep-files]",
    about: "Start a new session from this one, up to a turn (the last by default)",
    example: "/fork 3",
  },
  {
    name: "goal",
    args: "[objective | pause | resume | clear | rounds <n>]",
    about: "Keep working on an objective until Zwans marks it done, or show the goal",
    example: "/goal migrate the settings page to the new form library",
  },
  {
    name: "study",
    args: "<topic>",
    about: "Learn a topic from the web and GitHub before working on it, and keep a guide to it",
    example: "/study how CRDTs merge text",
  },
];

/** What /fork's argument asks for: a turn (none for the last), and whether to leave the
 * files as they are. Null when it isn't one. */
export function parseFork(argument: string): { turn: number | null; files: boolean } | null {
  const words = argument.split(/\s+/).filter(Boolean);
  const files = !words.includes("--keep-files");
  const rest = words.filter((w) => w !== "--keep-files");
  if (rest.length > 1 || (rest[0] !== undefined && !/^\d+$/.test(rest[0]))) return null;
  return { turn: rest[0] === undefined ? null : Number(rest[0]), files };
}

/** What /agent with nothing after it says: the agent types there are, and which is on. */
export function describeAgents(agents: { name: string; description: string }[], current?: string | null): string {
  if (!agents.length) return "There are no agent types here: add one in .zwans/agents/.";
  const listed = agents.map((a) => `${a.name === current ? "* " : ""}${a.name}: ${a.description}`);
  return `${listed.join(" · ")} — /agent <name> works as one, /agent off goes back.`;
}

const OWN = ["loop", "budget", "plan", "go", "compact", "btw", "agent", "undo", "redo", "fork", "goal", "study"] as const;

export type Parsed =
  | { name: (typeof OWN)[number]; argument: string }
  | { name: "custom"; command: string; argument: string }
  | { name: "unknown"; typed: string };

/**
 * The command a message is, or null when it's a message for the model. As in the terminal,
 * a command is "/" and a name as the first word; "/etc/hosts is wrong" has a second slash,
 * so it's a message.
 */
export function parseCommand(text: string, custom: SlashCommand[] = []): Parsed | null {
  const trimmed = text.trim();
  const first = trimmed.split(/\s+/, 1)[0] ?? "";
  if (!/^\/[a-z][a-z0-9-]*$/i.test(first)) return null;
  const name = first.slice(1).toLowerCase();
  const argument = trimmed.slice(first.length).trim();
  const own = OWN.find((n) => n === name);
  if (own) return { name: own, argument };
  if (custom.some((c) => c.name === name)) return { name: "custom", command: name, argument };
  return { name: "unknown", typed: first };
}

/** The commands to offer while a "/" and the start of a name are being typed: Zwans's own
 * first, then the project's and yours. */
export function matching(draft: string, custom: SlashCommand[] = []): SlashCommand[] {
  if (!/^\/[a-z0-9-]*$/i.test(draft)) return [];
  const typed = draft.slice(1).toLowerCase();
  return [...COMMANDS, ...custom].filter((c) => c.name.startsWith(typed));
}

export interface LoopState {
  check: string;
  round: number; // the turns done so far
  rounds: number;
  active: boolean;
  lastFailed: boolean;
  /** /loop fresh: each round starts with a clean conversation. */
  fresh: boolean;
}

/** Where the latest /loop stands, from the session's events; null when there's been none. */
export function loopState(events: RawEvent[]): LoopState | null {
  let state: LoopState | null = null;
  for (const event of events) {
    if (event.type === "loop_checked") {
      state = {
        check: String(event.check ?? ""),
        round: Number(event.round ?? 0),
        rounds: Number(event.rounds ?? 0),
        active: true,
        lastFailed: !event.passed,
        fresh: Boolean(event.fresh),
      };
    } else if (event.type === "loop_ended" && state) {
      state = { ...(state as LoopState), active: false };
    }
  }
  return state;
}

/** How close a session is to its cap: under 80%, nearly there, or spent. */
export function budgetLevel(spent: number, cap: number): "ok" | "near" | "spent" {
  if (spent >= cap) return "spent";
  return spent >= cap * 0.8 ? "near" : "ok";
}
