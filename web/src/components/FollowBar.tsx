"use client";

import { Check, Copy, GitPullRequest, Square, X } from "lucide-react";
import { useState } from "react";
import type { FollowInfo } from "@/lib/api";
import { followCost, followHeading } from "@/lib/follow";
import { Burst } from "./Impact";

interface Props {
  follow: FollowInfo;
  /** The socket is open and the session can take a message. */
  ready: boolean;
  /** Stops following; once it's over, puts the bar away. */
  onStop: () => void;
}

/**
 * Above the composer while Zwans follows a pull request: one line with what it's waiting
 * for, and Stop. Once it's over, what was done folds out, with replies to copy.
 */
export function FollowBar({ follow, ready, onStop }: Props) {
  const [copied, setCopied] = useState(false);
  const over = follow.state === "ended";
  const cost = followCost(follow);
  const copy = async () => {
    await navigator.clipboard.writeText(follow.summary);
    setCopied(true);
  };
  return (
    <div className="plan-bar follow-bar" role="status" aria-label="Pull request">
      <span className="burst-from">
        <GitPullRequest size={15} aria-hidden="true" />
        <Burst when={follow.reason === "green" || follow.reason === "merged"} />
      </span>
      <span className="plan-bar-text">
        <a href={follow.url} target="_blank" rel="noreferrer">
          <strong>PR #{follow.number}</strong>
        </a>{" "}
        {over ? followHeading(follow) : follow.line}
        {cost && <span className="muted"> · {cost}</span>}
      </span>
      <span className="plan-bar-actions">
        <button className="button button-quiet button-small" onClick={onStop} disabled={!ready}>
          {over ? <X size={12} aria-hidden="true" /> : <Square size={11} aria-hidden="true" />}
          {over ? " Dismiss" : " Stop"}
        </button>
      </span>
      {over && follow.summary && (
        <details className="follow-summary">
          <summary>What happened</summary>
          <pre>{follow.summary}</pre>
          <button className="button button-quiet button-small" onClick={() => void copy()}>
            {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
            {copied ? " Copied" : " Copy"}
          </button>
        </details>
      )}
    </div>
  );
}
