"use client";

import { Pause, Play, Target, X } from "lucide-react";
import type { GoalInfo } from "@/lib/api";
import { goalRounds } from "@/lib/goal";
import { Burst } from "./Impact";

interface Props {
  goal: GoalInfo;
  running: boolean;
  /** The socket is open and the session can take a message. */
  ready: boolean;
  onPause: () => void;
  onResume: () => void;
  onClear: () => void;
}

const STATES: Record<GoalInfo["status"], string> = {
  active: "Goal",
  paused: "Goal, paused",
  complete: "Goal complete",
  blocked: "Goal blocked",
};

/**
 * Above the composer while the session has a goal (/goal), as plan mode's bar is: the
 * objective, where it stands, and pause, resume and clear.
 */
export function GoalBar({ goal, running, ready, onPause, onResume, onClear }: Props) {
  const finished = goal.status === "complete" || goal.status === "blocked";
  return (
    <div className="plan-bar goal-bar" role="status" aria-label="Goal">
      <span className="burst-from">
        <Target size={15} aria-hidden="true" />
        <Burst when={goal.status === "complete"} />
      </span>
      <span className="plan-bar-text">
        <strong>{STATES[goal.status]}.</strong> {goal.objective}{" "}
        <span className="muted">
          {finished && goal.reason ? goal.reason : `${goalRounds(goal)}.`}
        </span>
      </span>
      <span className="plan-bar-actions">
        {goal.status === "active" && (
          <button className="button button-quiet button-small" onClick={onPause} disabled={!ready}>
            <Pause size={12} aria-hidden="true" /> Pause
          </button>
        )}
        {!running && !finished && (
          <button className="button button-quiet button-small" onClick={onResume} disabled={!ready}>
            <Play size={12} aria-hidden="true" /> {goal.status === "paused" ? "Resume" : "Carry on"}
          </button>
        )}
        <button className="button button-quiet button-small" onClick={onClear} disabled={!ready}>
          <X size={12} aria-hidden="true" /> Clear
        </button>
      </span>
    </div>
  );
}
