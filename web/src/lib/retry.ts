/**
 * A turn that ended in an error, and what asking again would mean for it. When the model never
 * answered, the server drops the prompt (Session.send), so it can simply be sent again. When
 * tools had already run, their work is still there: it can be carried on with, or undone and
 * started over.
 */
import type { Turn } from "./events";

export const KEEP_GOING = "That stopped on an error before you were done. Carry on from where you left off.";

/** What went wrong in a turn that ended in an error, or null if it didn't. */
export function failureOf(turn: Turn): string | null {
  const last = turn.items.at(-1);
  // Its end can be missing, when it was Zwans itself that failed.
  const failed = turn.stop ? turn.stop.reason === "error" : last?.kind === "error";
  if (!failed) return null;
  const said = turn.items.findLast((item) => item.kind === "error");
  return said?.kind === "error" ? said.message : "";
}

/** Whether the turn got anywhere before it failed, so that there's something to carry on with. */
export function gotSomewhere(turn: Turn): boolean {
  return turn.items.some((item) => item.kind === "tool");
}

/** Whether a failed turn can be asked again. A loop's turns are its own to repeat. */
export function canAskAgain(turn: Turn): boolean {
  return (
    failureOf(turn) !== null &&
    Boolean(turn.prompt.trim()) &&
    !turn.items.some((item) => item.kind === "loop-check" || item.kind === "loop-end")
  );
}

/** Whether the next turn is this one asked again: the same prompt under the same number, which
 * the server gives back when the model never answered. Then only its error is worth showing. */
export function askedAgain(turn: Turn, next: Turn | undefined): boolean {
  return (
    next !== undefined &&
    turn.number > 0 &&
    next.number === turn.number &&
    next.prompt === turn.prompt &&
    failureOf(turn) !== null &&
    !gotSomewhere(turn)
  );
}
