/** A room's state in the browser, kept from the messages its socket sends. */

import type { RoomMessage, RoomStatus } from "./api";

export const USER = "User";

export interface RoomState {
  room: RoomStatus | null;
  /** Why the last run stopped, when it's worth saying: the budget, an error, or a stop. */
  stopped: string | null;
  /** The person stopped it, which needs saying but isn't a problem. */
  byHand: boolean;
  /** A request the server refused. */
  problem: string | null;
}

export const EMPTY: RoomState = { room: null, stopped: null, byHand: false, problem: null };

export function applyRoomMessage(state: RoomState, message: RoomMessage): RoomState {
  const room = state.room;
  switch (message.type) {
    case "room":
      return { ...state, room: message };
    case "server_error":
      return { ...state, problem: message.message };
    case "room_stopped":
      return { ...state, stopped: stopNote(message.reason, message.detail), byHand: message.reason === "stopped" };
    case "speaker_started":
      if (!room) return state;
      return {
        ...state,
        stopped: null,
        problem: null,
        room: { ...room, running: true, speaking: { speaker: message.speaker, model: message.model, text: "" } },
      };
    case "speaker_text":
      if (!room?.speaking) return state;
      return { ...state, room: { ...room, speaking: { ...room.speaking, text: room.speaking.text + message.text } } };
    case "line_added":
      if (!room) return state;
      return {
        ...state,
        problem: message.line.speaker === USER ? null : state.problem,
        room: {
          ...room,
          lines: [...room.lines, message.line],
          dollars: message.dollars,
          speaking: message.line.speaker === USER ? room.speaking : null,
        },
      };
  }
}

function stopNote(reason: string, detail: string): string | null {
  if (reason === "turns") return null;
  if (reason === "stopped") return "Stopped.";
  return detail || reason;
}

/** How far round the wheel from the theme's accent each agent's colour is (rooms.css turns
 * it), in the room's order. The user has none: theirs is the accent itself, so no agent
 * comes close to it. */
export function hueOf(agents: { name: string }[], name: string): number | null {
  const index = agents.findIndex((a) => a.name === name);
  if (index < 0) return null;
  return HUES[index % HUES.length] ?? 0;
}

const HUES = [160, 280, 40, 200, 320, 80, 240, 120];

/** The agent a line hands the floor to: the first it mentions other than its own speaker. */
function mentioned(agents: { name: string }[], line: { speaker: string; text: string }): string | null {
  for (const [, name = ""] of line.text.matchAll(/@([A-Za-z][A-Za-z0-9_-]*)/g)) {
    const agent = agents.find((a) => a.name.toLowerCase() === name.toLowerCase());
    if (agent && agent.name !== line.speaker) return agent.name;
  }
  return null;
}

/** Who speaks after these lines: whoever the last one mentions, or else whoever has waited
 * longest. The same rule as the server's (Room.next_speaker in src/zwans/room.py), which
 * only says it between runs; this follows along while a reply is still being written. */
export function nextSpeaker(agents: { name: string }[], lines: { speaker: string; text: string }[]): string | null {
  const last = lines.at(-1);
  const asked = last && mentioned(agents, last);
  if (asked) return asked;
  const waiting = agents.filter((a) => a.name !== last?.speaker);
  const spoke = (name: string) => lines.findLastIndex((line) => line.speaker === name);
  return (waiting.length ? waiting : agents).reduce<string | null>(
    (best, a) => (best === null || spoke(a.name) < spoke(best) ? a.name : best),
    null,
  );
}

/** Who asked for line `index` by name, when someone did. */
export function askedBy(agents: { name: string }[], lines: { speaker: string; text: string }[], index: number): string | null {
  const before = lines[index - 1];
  return before && mentioned(agents, before) === lines[index]?.speaker ? before.speaker : null;
}

/** What's wrong with a room's agents, before the server has to say it, and whose fault it is. */
export function agentProblem(agents: { name: string; model: string }[]): { index: number; why: string } | null {
  const seen = new Set<string>();
  for (const [index, agent] of agents.entries()) {
    const name = agent.name.trim();
    if (!name) return { index, why: "Give every agent a name" };
    if (!/^[A-Za-z]/.test(name)) return { index, why: `${name} has to start with a letter` };
    if (name.toLowerCase() === USER.toLowerCase()) return { index, why: "User is you: pick another name" };
    if (seen.has(name.toLowerCase())) return { index, why: `Two agents are called ${name}` };
    seen.add(name.toLowerCase());
    if (!agent.model.trim()) return { index, why: `Choose a model for ${name}` };
  }
  return null;
}

/** An agent's name for the next one added: a short, distinct name not in use yet. */
export function nextAgentName(taken: string[]): string {
  const lower = new Set(taken.map((t) => t.toLowerCase()));
  return NAMES.find((n) => !lower.has(n.toLowerCase())) ?? `Agent${taken.length + 1}`;
}

const NAMES = ["Ada", "Bo", "Cy", "Dee", "Eli", "Fay", "Gus", "Hal"];

/** Who an @mention at the end of the draft could be, to complete it. */
export function mentionAt(draft: string, names: string[]): string[] {
  const match = /@([A-Za-z0-9_-]*)$/.exec(draft);
  if (!match) return [];
  const typed = (match[1] ?? "").toLowerCase();
  return names.filter((n) => n.toLowerCase().startsWith(typed) && n.toLowerCase() !== typed);
}
