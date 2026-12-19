/**
 * A side question (/btw) and its answer: asked about the conversation without joining it.
 * The server answers over the session's socket, in `aside_delta` messages and a closing
 * `aside_done`, each carrying the id the page gave the question. None of it is one of the
 * session's events, so it isn't in the transcript and a reload doesn't bring it back.
 */
import type { RawEvent } from "./events";

export interface Aside {
  id: string;
  question: string;
  answer: string;
  done: boolean;
  /** Why there's no answer, or why it stopped short. */
  error?: string;
}

/** A question about to be asked. Its id is made up here unless given: every page on the
 * session hears every answer, so two pages must never pick the same one. */
export function newAside(question: string, id: string = freshId()): Aside {
  return { id, question: question.trim(), answer: "", done: false };
}

function freshId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/** Whether a message from the socket is part of a side answer, not an event of the session. */
export function isAsideMessage(message: RawEvent): boolean {
  return message.type === "aside_delta" || message.type === "aside_done";
}

/** The side question after a message about it. One for another question, such as the one
 * this replaced or another tab's, changes nothing. */
export function applyAside(aside: Aside | null, message: RawEvent): Aside | null {
  if (!aside || message.id !== aside.id || aside.done) return aside;
  if (message.type === "aside_delta") return { ...aside, answer: aside.answer + String(message.text ?? "") };
  if (message.type !== "aside_done") return aside;
  const error = typeof message.error === "string" && message.error ? message.error : undefined;
  return { ...aside, done: true, error };
}
