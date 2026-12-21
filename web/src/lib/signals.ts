/** Window events one part of the page sends another that it doesn't render. */

/** The open session started, stopped or began waiting for an answer: the sidebar shows it
 * now rather than at its next refresh, which is up to three seconds away. */
export const SESSION_CHANGED = "zwans:session-changed";

export function sessionChanged(): void {
  window.dispatchEvent(new Event(SESSION_CHANGED));
}
