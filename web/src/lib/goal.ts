/**
 * The session's goal (/goal): an objective Zwans keeps working on, round after round, until
 * the model marks it complete or blocked. The server sends it in the status.
 */
import type { GoalInfo } from "./api";

/** "3 rounds so far, up to 10 a run" */
export function goalRounds(goal: GoalInfo): string {
  const used = `${goal.rounds_used} round${goal.rounds_used === 1 ? "" : "s"} so far`;
  return `${used}, up to ${goal.max_rounds} a run`;
}

/** What /goal with nothing after it says, as the terminal does. */
export function describeGoal(goal: GoalInfo | null | undefined): string {
  if (!goal) return "No goal. /goal <objective> sets one, and Zwans works on it until it's done.";
  const result = goal.reason ? ` ${goal.status === "blocked" ? "Blocked" : "Done"}: ${goal.reason}` : "";
  const next =
    goal.status === "active"
      ? "/goal pause stops it; /goal clear drops it."
      : goal.status === "paused"
        ? "/goal resume carries on; /goal clear drops it."
        : "/goal <objective> sets a new one.";
  return `Goal (${goal.status}): ${goal.objective} — ${goalRounds(goal)}.${result} ${next}`;
}
