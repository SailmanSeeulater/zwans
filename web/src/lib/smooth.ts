// Streamed text, shown at an even pace.
//
// A model's text arrives in bursts: a few dozen characters at once, then nothing for a
// moment. Shown as it arrives, a reply lurches forward a line at a time. Instead the text
// on screen chases what has arrived, a few characters each frame, going faster the further
// behind it is, so it reads as steady typing and never lags far.

/** Characters a second when caught up: about a fast reader's pace. */
const BASE_RATE = 90;
/** How quickly the backlog is worked off: per second, this many times the backlog. */
const CATCH_UP = 8;
/** Once the reply has all arrived, the rest is shown this many times faster. */
const FINISH = 4;

/** How much of `total` characters to show after `seconds` more, having shown `shown`. */
export function advance(shown: number, total: number, seconds: number, live: boolean, text?: string): number {
  if (shown >= total) return total;
  const backlog = total - shown;
  const rate = (BASE_RATE + backlog * CATCH_UP) * (live ? 1 : FINISH);
  let next = Math.min(total, shown + Math.max(1, Math.round(rate * seconds)));
  // Never between the two halves of a character outside the BMP, such as an emoji.
  if (text && next < total) {
    const code = text.charCodeAt(next - 1);
    if (code >= 0xd800 && code <= 0xdbff) next += 1;
  }
  return next;
}

const FENCE = /^ {0,3}(```|~~~)/;

/**
 * Text cut off mid-way, made to render as it will once finished: an unclosed `code` span or
 * **bold** is closed rather than showing its marker as a literal for a moment, and a marker
 * with nothing after it yet is left out, rather than flashing a rule (****) or a stray `.
 */
export function heal(text: string): string {
  const lines = text.split("\n");
  let inFence = false;
  for (const line of lines) if (FENCE.test(line)) inFence = !inFence;
  if (inFence) return text; // an unclosed fence already renders as code to the end
  const start = text.lastIndexOf("\n\n") + 1;
  const head = text.slice(0, start);
  let tail = text.slice(start);
  let closing = "";
  const ticks = (tail.match(/`+/g) ?? []).filter((run) => run.length === 1).length;
  if (ticks % 2 === 1) {
    if (tail.endsWith("`")) tail = tail.slice(0, -1);
    else closing += "`";
  }
  const outsideCode = tail.replace(/`[^`]*`?/g, "");
  const stars = (outsideCode.match(/\*\*/g) ?? []).length;
  if (stars % 2 === 1) {
    if (tail.endsWith("**")) tail = tail.slice(0, -2);
    else closing += "**";
  }
  return head + tail.replace(/\s+$/, (space) => (closing ? "" : space)) + closing;
}
