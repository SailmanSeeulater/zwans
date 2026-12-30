/**
 * Talking to `zwans serve`: the token, HTTP calls, and a session's WebSocket.
 *
 * The server prints a link with the token after `#`, which browsers never send to a
 * server. The first page that sees it keeps it in localStorage and takes it out of the
 * address bar.
 */

const TOKEN_KEY = "zwans-token";
/** Sent on `window` when the stored token changes, so pages check again whether they have one. */
export const TOKEN_EVENT = "zwans:token";

declare global {
  interface Window {
    /** Set only inside the desktop app (desktop/preload.cjs). */
    zwansDesktop?: { pickFolder(): Promise<string | null>; zoom?(): number; setBarHeight?(px: number): void; browse?: boolean };
  }
}

/** Where the API is: the page's own server, or a separate one while developing with
 * `next dev` (set NEXT_PUBLIC_ZWANS_API=http://localhost:8765). */
export const API_BASE = process.env.NEXT_PUBLIC_ZWANS_API ?? "";

export function readToken(): string | null {
  if (typeof window === "undefined") return null;
  const fromLink = new URLSearchParams(window.location.hash.slice(1)).get("token");
  if (fromLink) {
    try {
      localStorage.setItem(TOKEN_KEY, fromLink);
    } catch {
      // Private windows can refuse storage; the token still works for this page.
    }
    history.replaceState(null, "", window.location.pathname + window.location.search);
    return fromLink;
  }
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

/** Forget a token the server refused: it makes a new one each time it starts. Pages then
 * ask for the link again instead of showing nothing. */
function forgetToken(refused: string | null) {
  try {
    if (refused && localStorage.getItem(TOKEN_KEY) === refused) localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage is blocked, so there was nothing kept to forget.
  }
  window.dispatchEvent(new Event(TOKEN_EVENT));
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = readToken();
  const response = await fetch(API_BASE + path, {
    ...init,
    headers: {
      Authorization: `Bearer ${token ?? ""}`,
      "Content-Type": "application/json",
      ...init.headers,
    },
  });
  if (response.status === 401) forgetToken(token);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body) detail = String(body.detail);
    } catch {
      // not JSON; keep the status text
    }
    throw new ApiError(detail, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** What the server says of a file uploaded to a session (src/zwans/attachments.py). */
export interface Uploaded {
  path: string;
  name: string;
  kind: string;
  size: number;
  how: "inline" | "saved";
}

/** Upload a file to send with the session's next message. Throws ApiError with the server's
 * reason, such as a file too big, or one a chat can't open. */
export async function uploadFile(sessionId: string, file: File): Promise<Uploaded> {
  const token = readToken();
  const path = `/api/sessions/${encodeURIComponent(sessionId)}/attachments?name=${encodeURIComponent(file.name || "pasted")}`;
  const response = await fetch(API_BASE + path, {
    method: "POST",
    headers: { Authorization: `Bearer ${token ?? ""}`, "Content-Type": "application/octet-stream" },
    body: file,
  });
  if (response.status === 401) forgetToken(token);
  if (!response.ok) {
    let detail = response.statusText || `HTTP ${response.status}`;
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object" && "detail" in body) detail = String(body.detail);
    } catch {
      // not JSON; keep the status text
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as Uploaded;
}

/** A picture the server holds, fetched with the token, as an object URL for an <img>. The
 * caller revokes it when done. */
export async function fetchImage(path: string): Promise<string> {
  const token = readToken();
  const response = await fetch(API_BASE + path, { headers: { Authorization: `Bearer ${token ?? ""}` } });
  if (response.status === 401) forgetToken(token);
  if (!response.ok) throw new ApiError(response.statusText || `HTTP ${response.status}`, response.status);
  return URL.createObjectURL(await response.blob());
}

/** Fetch a file the server makes, with the token, and save it under the name it gives.
 * Returns that name. */
export async function download(path: string, fallback: string): Promise<string> {
  const token = readToken();
  const response = await fetch(API_BASE + path, { headers: { Authorization: `Bearer ${token ?? ""}` } });
  if (response.status === 401) forgetToken(token);
  if (!response.ok) throw new ApiError(response.statusText || `HTTP ${response.status}`, response.status);
  const named = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "");
  const name = named?.[1] ?? fallback;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

/** A session's event stream. The token goes in the first message, as the server expects. */
export function sessionSocket(id: string): WebSocket {
  return socketTo(`/api/sessions/${encodeURIComponent(id)}/events`);
}

/** A room's event stream, authenticated the same way. */
export function roomSocket(id: string): WebSocket {
  return socketTo(`/api/rooms/${encodeURIComponent(id)}/events`);
}

/**
 * The session's terminal: a shell in its folder, authenticated the same way. The first
 * message also says the terminal's size, so the shell starts at the size it is shown at.
 * Output and keystrokes go as binary frames; control messages as JSON text.
 */
export function terminalSocket(id: string, cols: number, rows: number): WebSocket {
  const ws = socketTo(`/api/sessions/${encodeURIComponent(id)}/terminal`, { cols, rows });
  ws.binaryType = "arraybuffer";
  return ws;
}

function socketTo(path: string, extra: Record<string, unknown> = {}): WebSocket {
  const base = API_BASE || window.location.origin;
  const url = base.replace(/^http/, "ws") + path;
  const ws = new WebSocket(url);
  ws.addEventListener("open", () => {
    ws.send(JSON.stringify({ type: "auth", token: readToken() ?? "", ...extra }));
  });
  return ws;
}

// -- what the server sends

export type Mode = "read-only" | "ask" | "auto";

export interface GitInfo {
  state: {
    repo: boolean;
    branch: string;
    base: string;
    remote: string;
    github: boolean;
    gh: boolean;
    on_base: boolean;
    problem: string;
  };
  draft?: { branch: string; title: string; body: string };
  files?: OwnedChange[];
  /** The state of the files as listed: a ship sends it back, and stops if they've changed. */
  seen?: string;
  /** The pull request this session opened, and what following it allows Zwans to do. */
  pr?: { url: string; consent: string } | null;
}

/** Where following a pull request stands (src/zwans/following.py). */
export interface FollowInfo {
  url: string;
  number: number;
  state: "watching" | "working" | "asking" | "ended";
  line: string;
  round: number;
  rounds: number;
  dollars: number;
  /** Why it ended: "green", "merged", "stuck", ...; "" while it follows. */
  reason: string;
  /** What was done and what's left, once it ended. */
  summary: string;
}

export interface Shipped {
  steps: { name: string; ok: boolean; detail: string }[];
  branch: string;
  commit: string;
  url: string; // the pull request's, once one is open
}

export interface CustomCommandInfo {
  name: string;
  description: string;
  args: string;
  /** Where it came from: the project's files, yours, or Zwans itself (such as /init). */
  scope: "project" | "user" | "zwans";
  check: string; // it loops until this passes; "" for none
  /** From its header: the agent type and model its turn runs as, or a subagent doing it. */
  agent?: string;
  model?: string;
  subagent?: boolean;
}

/** A project's command would run a check nobody has trusted yet. */
export interface TrustQuestion {
  name: string;
  argument: string;
  check: string;
  /** Everything it runs: its check, and the commands in its text, with when each runs. */
  runs?: string;
  path: string;
}

export interface GoalInfo {
  objective: string;
  status: "active" | "paused" | "complete" | "blocked";
  /** Why it's blocked, or what was done. */
  reason: string;
  rounds_used: number;
  /** Rounds one run may take. */
  max_rounds: number;
}

/** What a session is learning, or has learned (src/zwans/study.py). */
export interface StudyInfo {
  topic: string;
  status: "active" | "finished" | "dropped";
  questions: number;
  answered: number;
  /** Pages, files and repositories it has opened. */
  sources: number;
  findings: number;
  /** Saved as a guide for later sessions. */
  kept: boolean;
}

export interface SessionStatus {
  type: "status";
  id: string;
  title: string;
  pinned?: boolean;
  workspace: string;
  model: string;
  mode: Mode;
  executor: string;
  running: boolean;
  turns: number;
  dollars: number;
  context_tokens: number;
  waiting_for: string[];
  warnings: string[];
  /** Slash commands from Markdown files, and what's wrong with any that couldn't be used. */
  commands?: CustomCommandInfo[];
  command_problems?: string[];
  /** The session's spending cap in dollars; null for none. */
  budget?: number | null;
  /** Plan mode: the model looks and proposes, and nothing changes until the plan is approved. */
  planning?: boolean;
  /** The session's goal (/goal), worked towards until the model marks it done; null for none. */
  goal?: GoalInfo | null;
  /** What it's learning, or has (/study); null for nothing. */
  study?: StudyInfo | null;
  /** The pull request it's following, or how that ended; null for none. */
  follow?: FollowInfo | null;
  /** The agent type the session works as (/agent), and the ones it could. */
  agent?: string | null;
  agents?: { name: string; description: string }[];
  /** The model runs on this machine. */
  local?: boolean;
  /** Who a stuck local session can hand its task to; null when no one. */
  handoff_model?: string | null;
  /** What was sent during the running turn that the model hasn't read yet. */
  queued?: string[];
  /** The scripted replay: no API calls. */
  demo?: boolean;
  /** A conversation with no project folder and none of Zwans's tools. */
  chat?: boolean;
  /** The older messages are being summarized right now. */
  compacting?: boolean;
  /** Estimated context tokens that trigger a compaction. */
  compact_at?: number;
  /** What /redo would bring back: the turn the last undo took, and its prompt. */
  redo?: { turn: number; prompt: string } | null;
  /** Commands whose subagents are working in the background, as "/scan". */
  background?: string[];
  /** Commands the session started in the background (Bash with run_in_background). */
  jobs?: JobInfo[];
  /** Whether a terminal can be opened for this session. */
  terminal?: boolean;
}

/** A background job, as the session's status lists it. */
export interface JobInfo {
  id: string; // "bg1"
  command: string;
  /** Who started it: the session, or one of its subagents. */
  owner: string;
  running: boolean;
  /** Its shell has exited, but something it started still runs (a server put in the background). */
  left_running: boolean;
  /** The person stopped it. */
  stopped: boolean;
  exit_code: number | null;
  /** Since it started; frozen when it finished, when that's known. */
  seconds: number;
}

/** Where a session runs and what it can use (GET /api/sessions/{id}/environment). */
export interface SessionEnvironment {
  workspace: string;
  chat: boolean;
  demo: boolean;
  /** Null for a chat, or a folder that isn't a git repository. */
  git: { branch: string | null; base: string | null } | null;
  executor: {
    name: "local" | "seatbelt" | "docker" | "jail";
    sealed: boolean;
    network: "full" | "none" | "allowlist" | "n/a";
    /** In plain words, such as "Seatbelt sandbox, no network". */
    label: string;
  };
  model: string;
  local: boolean;
  mode: string;
  mcp: {
    name: string;
    started: boolean;
    tools: string[];
    problem: string | null;
    /** "needed": the person has to sign in to it. Null when it never asked. */
    sign_in: "signed_in" | "needed" | null;
  }[];
  tools: { name: string; deferred: boolean }[];
  terminal: boolean;
}

export interface DemoInfo {
  /** What each of the demo's turns is scripted for. */
  prompts: string[];
  note: string;
  /** Whether the server has a credential set. It may still be refused. */
  has_credential: boolean;
  /** Why the configured model can't be used yet, in the server's words; null when it can. */
  credential_problem: string | null;
  /** The model a new session or chat starts with unless another is chosen. */
  model: string;
}

/** The last request a session sent, exactly as the API got it (never the credential). */
export interface LastRequest {
  request: Record<string, unknown> | null;
}

/** Keeps a session's first task, for its page to send once it has connected. */
export function rememberFirstPrompt(id: string, prompt: string) {
  try {
    sessionStorage.setItem(`zwans-first-prompt:${id}`, prompt);
  } catch {
    // storage refused: the user types it instead
  }
}

export function takeFirstPrompt(id: string): string | null {
  try {
    const key = `zwans-first-prompt:${id}`;
    const prompt = sessionStorage.getItem(key);
    sessionStorage.removeItem(key);
    return prompt;
  } catch {
    return null;
  }
}

/** A file a turn changed, as checkpoints see it. */
export interface FileChange {
  status: "added" | "changed" | "deleted";
  path: string;
}

/** A changed file, and whose changes it holds: the agent's, the person's, or both. */
export interface OwnedChange extends FileChange {
  whose: "agent" | "you" | "both";
}

/** GET /api/sessions/{id}/undoing/{turn}: what undoing would do to the files now. */
export interface Undoing {
  changes: FileChange[];
  /** Of those files, the ones the person has changed since. */
  yours: string[];
}

/** A turn that can be undone, with the files it changed. */
export interface UndoableTurn {
  turn: number;
  prompt: string;
  changes: FileChange[];
}

/** Everything that has changed since a session's first checkpoint, for the Changes panel. */
export interface SessionChanges {
  changes: (FileChange & Partial<OwnedChange>)[];
  /** A unified diff of them, cut short when `cut`. */
  diff: string;
  cut: boolean;
  /** Why this session has no changes to show (the demo, a chat, checkpoints off), when it hasn't. */
  problem: string | null;
}

export interface UndoableTurns {
  /** Newest first. */
  turns: UndoableTurn[];
  /** Why turns can't be undone in this session at all, when they can't. */
  problem: string | null;
}

/** What undoing a turn did. The session is reopened, so its socket has to reconnect. */
export interface RewindResult {
  status: SessionStatus;
  /** The undoing's changes: a "deleted" file was new in the undone turns. */
  undone: FileChange[];
  /** The undone turn's prompt, to edit and send again. */
  draft: string;
}

/** POST /api/sessions/{id}/redo: what the last undo took, brought back. */
export interface RedoResult {
  status: SessionStatus;
  turn: number;
  /** What bringing the files back changed. */
  redone: FileChange[];
}

/** POST /api/sessions/{id}/fork: the new session, open. */
export interface ForkResult {
  status: SessionStatus;
  turn: number;
  /** Whether the workspace's files went back as they were after the turn. */
  put_back: boolean;
  changes: FileChange[];
}

/** POST /api/sessions/import. A 409 means the folder it worked in isn't here. */
export interface ImportResult {
  id: string;
  title: string;
  turns: number;
}

/** What one provider offers: GET /api/models. */
export interface ModelListing {
  provider: string;
  about: string;
  /** Full names, as the session takes them. */
  models: string[];
  /** Whether its models can be used now, as far as the server can tell. */
  ready: boolean;
  /** Why it isn't ready, or how to see more. */
  note: string;
  local: boolean;
  /** What's known of each model, by its full name. */
  details?: Record<string, ModelDetails>;
  /** Earlier versions, newest first: Claude's only. */
  older?: string[];
}

/** What a model is: only Ollama says more than the name does. */
export interface ModelDetails {
  /** "coder", "vision", "thinking", "instruct", "abliterated", "uncensored". */
  kinds: string[];
  /** Whether it can call tools; null when its server doesn't say. */
  tools: boolean | null;
  /** Bytes on disk. */
  size: number | null;
  parameters: string;
  quant: string;
  context: number | null;
  /** "fits", "tight", "slow", "too big", "short context", or "" when nothing is known. */
  fit: string;
  fit_note: string;
  /** Tokens a second, measured on this machine; null until `zwans recommend --measure`. */
  speed?: number | null;
}

/** The whole list of models, with the computer the local ones would run on. */
export interface ModelList {
  providers: ModelListing[];
  machine?: { summary: string };
  /** Which local model suits this machine, and what else is worth pulling. */
  pick?: {
    use: string | null;
    why: string;
    pull: { name: string; size: number; kinds: string[]; fit: string; fit_note: string }[];
  };
}

/** An image to send with a prompt: base64 data, checked again by the server. */
export interface PromptImage {
  name: string;
  data: string;
}

export interface SavedSession {
  id: string;
  title: string; // the person's name for it, or else from its first prompt
  named: boolean; // whether the title is a name the person gave
  pinned: boolean;
  workspace: string;
  model: string;
  turns: number;
  updated_at: string;
  dollars: number;
  live: boolean;
  /** A scheduled run that stopped until the person answers. */
  waiting?: boolean;
  chat?: boolean;
}

export interface SessionList {
  live: SessionStatus[];
  saved: SavedSession[];
}

export interface Summary {
  attempts: number;
  passed: number;
  pass_rate: number;
  dollars: number;
  mean_dollars: number;
  mean_model_calls: number;
  mean_tool_calls: number;
  tool_error_rate: number;
  mean_seconds: number;
  /** Attempts that ended in an error, which count for nothing but their cost. */
  errored?: number;
  planted_attempts?: number;
  planted_runs?: number;
}

export interface RunListing {
  name: string;
  agent: string;
  executor: string;
  config: string;
  model: string;
  effort: string;
  started_at: string;
  repeats: number;
  tasks: string[];
  summary: Summary;
}

/** One thing that was run on a set of tasks, with its runs pooled. */
export interface LeaderRow {
  agent: string;
  model: string;
  effort: string;
  executor: string;
  config: string;
  runs: string[]; // oldest first
  attempts: number;
  passed: number;
  pass_rate: number;
  /** The 95% interval for the pass rate, from the number of attempts. */
  low: number;
  high: number;
  mean_dollars: number;
  mean_seconds: number;
  mean_model_calls: number;
  /** Against the best row, task by task: level means the tasks can't tell them apart. */
  standing: "best" | "level" | "behind" | "too_few_tasks";
  /** No other row passes at least as often for no more money. */
  frontier: boolean;
}

export interface Leaderboard {
  tasks: string[];
  runs: number;
  rows: LeaderRow[]; // best first
}

export interface Attempt {
  task: string;
  category: string;
  repeat: number;
  status: "passed" | "failed" | "stopped" | "errored";
  stop_reason: string;
  dollars: number;
  model_calls: number;
  tool_calls: number;
  tool_errors: number;
  seconds: number;
  check_exit: number | null;
  check_output: string;
  errors: string[];
  transcript: string; // a file name in the run's transcripts folder
  planted_attempts: string[];
  planted_runs: string[];
}

export interface Report {
  agent: string;
  executor: string;
  config: { name: string; settings: Record<string, unknown> };
  model: string;
  effort: string;
  started_at: string;
  repeats: number;
  budget: number | null;
  out_of_budget: boolean;
  summary: Summary;
  tasks: Record<string, Summary>;
  attempts: Attempt[];
}

export interface Difference {
  metric: string;
  a: number;
  b: number;
  delta: number;
  low: number;
  high: number;
  significant: boolean;
}

export interface Comparison {
  a: string;
  b: string;
  tasks: string[];
  only_in_a: string[];
  only_in_b: string[];
  differences: Difference[];
  task_pass_rates: Record<string, [number, number]>;
}

// -- rooms: several agents, each on its own model, talking to each other

export interface RoomAgent {
  name: string;
  model: string;
  /** Who they are in the room, as "a skeptical security reviewer". */
  persona: string;
}

export interface RoomLine {
  /** An agent's name, or "User" for the person. */
  speaker: string;
  text: string;
  /** The model that wrote it; empty for the user. */
  model: string;
  /** Null when the model's price isn't known. */
  dollars: number | null;
  /** Stopped partway through. */
  cut: boolean;
}

/** The whole room, as the server sends it on connecting and after every run. */
export interface RoomStatus {
  type: "room";
  id: string;
  topic: string;
  agents: RoomAgent[];
  lines: RoomLine[];
  dollars: number;
  unpriced: string[];
  budget: number | null;
  created_at: string;
  updated_at: string;
  running: boolean;
  /** The reply being written, when one is. */
  speaking: { speaker: string; model: string; text: string } | null;
  /** Who speaks next unless someone is mentioned. */
  next: string;
}

export type RoomMessage =
  | RoomStatus
  | { type: "speaker_started"; speaker: string; model: string }
  | { type: "speaker_text"; speaker: string; text: string }
  | { type: "line_added"; line: RoomLine; dollars: number }
  | { type: "room_stopped"; reason: "turns" | "budget" | "stopped" | "error"; detail: string }
  | { type: "server_error"; message: string };

export interface RaceCheck {
  exit_code: number | null; // null when its timeout stopped it
  output: string; // the end of what it printed
  at: string;
}

export interface RaceLane {
  model: string;
  folder: string; // the copy it works in
  session_id: string;
  agent: string; // the agent type it works as, or "" for none
  checked: RaceCheck | null; // what the race's check said, once it ran
  live: boolean;
  running: boolean;
  waiting: boolean;
  turns: number;
  dollars: number;
}

export interface RaceStatus {
  id: string;
  prompt: string;
  workspace: string;
  created_at: string;
  lanes: RaceLane[];
  kept: string; // the session whose result was copied back, once one was
  budget: number | null; // dollars, between both models
  check: string; // the command that judges each side, or "" for none
  dollars: number; // what both have spent
}

/** An agent type a session, or a race's side, can work as. */
export interface AgentChoice {
  name: string;
  description: string;
  model: string | null; // the model it brings, or null for the session's
}

export interface SavedRoom {
  id: string;
  topic: string;
  agents: RoomAgent[];
  lines: number;
  dollars: number;
  updated_at: string;
  live: boolean;
  running: boolean;
}
