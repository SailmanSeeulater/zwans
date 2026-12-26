import type { FollowInfo } from "./api";

const STATES: Record<string, string> = {
  green: "is green",
  merged: "was merged",
  closed: "was closed",
  "needs you": "needs you",
  waiting: "needs your OK",
  stopped: "isn't followed any more",
};

/** What following a pull request comes to, in a word or two after its number. */
export function followHeading(follow: FollowInfo): string {
  if (follow.state !== "ended") return "";
  return STATES[follow.reason] ?? "isn't done";
}

/** What it has used: "round 2 of 5, $0.31", or nothing before the first round. */
export function followCost(follow: FollowInfo): string {
  if (follow.round === 0) return "";
  return `round ${follow.round} of ${follow.rounds}, $${follow.dollars.toFixed(2)}`;
}
