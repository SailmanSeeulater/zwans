"use client";

import { useContext, useEffect, useState } from "react";
import { Check, CornerDownRight, GitFork, ImageIcon, Repeat, RefreshCw, RotateCcw } from "lucide-react";
import {
  canAlwaysAllow,
  diffOf,
  keyArgument,
  writeKind,
  type Item,
  type ToolCall,
  type Turn,
} from "@/lib/events";
import { lastLine } from "@/lib/format";
import { usePrefs } from "@/lib/usePrefs";
import { replyText } from "@/lib/reply";
import { askedAgain, canAskAgain, failureOf, gotSomewhere } from "@/lib/retry";
import { studyStep } from "@/lib/study";
import { TODO_TOOL, todosOf } from "@/lib/todos";
import { moodOf, phaseOfCall } from "@/lib/working";
import { ActionButton, CopyButton } from "./Actions";
import { AppView } from "./AppView";
import { DiffBody } from "./DiffBody";
import { DiffCount } from "./Glance";
import { Reply } from "./Markdown";
import { FileChip, ResultImages, ResultMedia } from "./Media";
import { StudyCard } from "./Study";
import { Ticks } from "./Ticks";
import { TodoList } from "./TodoList";
import { Arrived, Burst } from "./Impact";
import { Press } from "./Press";
import { Enter, ZMark } from "./Working";

export type Answer = "once" | "always" | "no";

interface Props {
  turns: Turn[];
  /** Set for a live session: lets the user answer permission questions. */
  onAnswer?: (callId: string, answer: Answer) => void;
  /** Turns that can be undone, by number, and what to do when one is chosen. */
  undoable?: Set<number>;
  onUndo?: (turn: number) => void;
  /** Set while a live session's turn runs: the last reply gets a caret as it arrives. */
  streaming?: boolean;
  /** Set once the backlog has been shown: what arrives after eases in. */
  animate?: boolean;
  /** Send the last turn's prompt again, in place of that turn. */
  onRetry?: (turn: number) => void;
  /** After the last turn failed: ask it again, or have it carry on from where it stopped. */
  onAfterError?: (turn: Turn, how: "again" | "on") => void;
  /** Start a new session with the conversation up to the end of a turn. */
  onFork?: (turn: number) => void;
}

export function Conversation({ turns, onAnswer, undoable, onUndo, streaming = false, animate = false, onRetry, onAfterError, onFork }: Props) {
  if (turns.length === 0) return <p className="muted">Nothing yet.</p>;
  return (
    <div>
      {turns.map((turn, i) =>
        askedAgain(turn, turns[i + 1]) ? (
          <FailedTry key={i} turns={turns} at={i} />
        ) : (
        <section key={i} className="turn">
          {(turn.prompt || turn.images > 0 || (turn.files?.length ?? 0) > 0) && (
            <Enter live={animate}>
            <div className="prompt-row" data-sent={animate || undefined}>
              {onUndo && undoable?.has(turn.number) && (
                <button
                  className="button button-quiet undo-button"
                  onClick={() => onUndo(turn.number)}
                  aria-label={`Undo turn ${turn.number}`}
                  title="Put the files back as they were before this turn, and drop it and later turns"
                >
                  <RotateCcw size={13} aria-hidden="true" />
                  Undo
                </button>
              )}
              {turn.prompt && (
                <span className="msg-actions msg-actions-prompt">
                  <CopyButton text={turn.prompt} label="Copy the prompt" />
                </span>
              )}
              <div className="prompt">
                {turn.prompt}
                {turn.images > 0 && (
                  <span className="prompt-images">
                    <ImageIcon size={13} aria-hidden="true" />
                    {turn.images === 1 ? "1 image" : `${turn.images} images`}
                  </span>
                )}
                {turn.files && turn.files.length > 0 && (
                  <span className="prompt-files" aria-label="Attached files">
                    {turn.files.map((file) => (
                      <FileChip key={file.path} name={file.name} kind={file.kind} size={file.size} />
                    ))}
                  </span>
                )}
              </div>
            </div>
            </Enter>
          )}
          {turn.items.map((item, j) => (
            <Enter key={j} live={animate}>
              <ItemView
                item={item}
                onAnswer={onAnswer}
                streaming={streaming && i === turns.length - 1 && j === turn.items.length - 1}
                afterError={
                  onAfterError && i === turns.length - 1 && item.kind === "error" && j === lastError(turn) && canAskAgain(turn)
                    ? { gotSomewhere: gotSomewhere(turn), act: (how) => onAfterError(turn, how) }
                    : undefined
                }
              />
            </Enter>
          ))}
          <Enter live={animate}>
            <TurnFoot
              turn={turn}
              onRetry={
                onRetry && i === turns.length - 1 && turn.prompt && undoable?.has(turn.number) && failureOf(turn) === null
                  ? () => onRetry(turn.number)
                  : undefined
              }
              onFork={onFork && turn.number > 0 ? () => onFork(turn.number) : undefined}
            />
          </Enter>
        </section>
        ),
      )}
    </div>
  );
}

const lastError = (turn: Turn) => turn.items.findLastIndex((item) => item.kind === "error");

/** A prompt that failed and was asked again, as one line for however many tries it took. */
function FailedTry({ turns, at }: { turns: Turn[]; at: number }) {
  if (askedAgain(turns[at + 1]!, turns[at + 2])) return null; // the last of them says it
  let tries = 1;
  while (at - tries >= 0 && askedAgain(turns[at - tries]!, turns[at - tries + 1])) tries++;
  return (
    <p className="failed-try">
      <RefreshCw size={12} aria-hidden="true" />
      <span>
        Tried again{tries > 1 ? ` ${tries} times` : ""} after: {failureOf(turns[at]!)}
      </span>
    </p>
  );
}

type AfterError = { gotSomewhere: boolean; act: (how: "again" | "on") => void };

/** What went wrong and, at the end of the conversation, the way on from it. */
function ErrorNotice({ message, after }: { message: string; after?: AfterError }) {
  const [pressed, setPressed] = useState(false);
  // The turn that starts takes these away. If none does, they can be pressed again.
  useEffect(() => {
    if (!pressed) return;
    const timer = setTimeout(() => setPressed(false), 3000);
    return () => clearTimeout(timer);
  }, [pressed]);
  const act = (how: "again" | "on") => {
    setPressed(true);
    after?.act(how);
  };
  return (
    <div className="notice notice-bad error-notice" role="alert">
      <span className="error-notice-text">Error: {message}</span>
      {after && (
        <span className="error-notice-actions">
          {after.gotSomewhere && (
            <button
              className="button button-small"
              disabled={pressed}
              onClick={() => act("on")}
              title="Keep what it did so far, and have it carry on from there"
            >
              Keep going
            </button>
          )}
          <button
            className="button button-small"
            disabled={pressed}
            onClick={() => act("again")}
            title={after.gotSomewhere ? "Undo what this turn did, and send its prompt again" : "Send the same prompt again"}
          >
            <RefreshCw size={12} aria-hidden="true" data-spin={pressed || undefined} />
            {after.gotSomewhere ? "Start over" : "Try again"}
          </button>
        </span>
      )}
    </div>
  );
}

function TurnFoot({ turn, onRetry, onFork }: { turn: Turn; onRetry?: () => void; onFork?: () => void }) {
  if (!turn.stop) return null;
  const parts = [`${turn.modelCalls} model ${turn.modelCalls === 1 ? "call" : "calls"}`];
  const failed = failureOf(turn) !== null; // the error above has said so
  if (failed && turn.modelCalls === 0) return null;
  if (turn.stop.reason === "waiting") {
    parts.unshift("Stopped to ask you");
  } else if (turn.stop.reason !== "end_turn" && !failed) {
    parts.unshift(`Stopped: ${turn.stop.reason}${turn.stop.detail ? `, ${turn.stop.detail}` : ""}`);
  }
  const reply = replyText(turn);
  return (
    <div className="turn-foot">
      <span className="msg-actions">
        {reply && <CopyButton text={reply} label="Copy the reply" />}
        {onRetry && (
          <ActionButton label="Retry: undo this turn and send its prompt again" onClick={onRetry}>
            <RefreshCw size={13} aria-hidden="true" />
          </ActionButton>
        )}
        {onFork && (
          <ActionButton label={`Fork: a new session with the conversation up to turn ${turn.number}`} onClick={onFork}>
            <GitFork size={13} aria-hidden="true" />
          </ActionButton>
        )}
      </span>
      <TurnEnd ok={turn.stop.reason === "end_turn"}>{parts.join(" · ")}</TurnEnd>
    </div>
  );
}

/** A turn's last line. One that ends while you watch signs off with the mark, drawn once. */
function TurnEnd({ ok, children }: { ok: boolean; children: string }) {
  const arrived = useContext(Arrived);
  return (
    <span className="turn-end">
      {arrived && ok && <ZMark size={12} mood="done" />}
      {children}
    </span>
  );
}

function LoopCheck({ item }: { item: Extract<Item, { kind: "loop-check" }> }) {
  const when = item.round === 0 ? "before starting" : `after turn ${item.round} of ${item.rounds}`;
  const how = item.passed ? "passes" : item.exitCode === null ? "timed out" : `fails (exit ${item.exitCode})`;
  return (
    <details className="loop-check" data-passed={item.passed || undefined}>
      <summary>
        <Repeat size={13} aria-hidden="true" />
        <span className="mono">{item.check}</span>
        <span className="loop-check-how">{how}</span>
        <span className="muted small">{when}</span>
      </summary>
      {item.output ? <pre className="raw">{item.output}</pre> : <p className="muted small">No output.</p>}
    </details>
  );
}

interface ItemProps {
  item: Item;
  onAnswer?: Props["onAnswer"];
  streaming: boolean;
  afterError?: AfterError;
}

function ItemView({ item, onAnswer, streaming, afterError }: ItemProps) {
  switch (item.kind) {
    case "text":
      return <Reply text={item.text} streaming={streaming} />;
    case "note":
      return <Thinking text={item.text} live={streaming} />;
    case "loop-check":
      return <LoopCheck item={item} />;
    case "loop-end":
      return (
        <div className="loop-end" data-reason={item.reason} role="status">
          <span className="burst-from">
            {item.reason === "passed" ? <Check size={13} aria-hidden="true" /> : <Repeat size={13} aria-hidden="true" />}
            <Burst when={item.reason === "passed"} />
          </span>
          <span>Loop: {item.detail.replace(/`([^`]+)`/g, "$1")}</span>
        </div>
      );
    case "steer":
      return (
        <div className="steer" aria-label="You, during the turn">
          <CornerDownRight size={13} aria-hidden="true" />
          <span className="steer-text">{item.text}</span>
        </div>
      );
    case "job":
      return (
        <div className="notice" role="status" title={item.command}>
          Background job {item.job} finished with exit code {item.exitCode ?? "unknown"}; Zwans told the agent.
        </div>
      );
    case "tool": {
      if (item.call.name === TODO_TOOL && !item.call.result?.isError) return <TodoCard call={item.call} />;
      const learned = studyStep(item.call);
      if (learned) return <StudyCard call={item.call} step={learned} />;
      return <ToolCard call={item.call} onAnswer={onAnswer} />;
    }
    case "error":
      return <ErrorNotice message={item.message} after={afterError} />;
    case "compacted":
      return <Press before={item.before} after={item.after} summary={item.summary} />;
    case "hook":
      return (
        <div className="notice notice-warn">
          {item.event === "follow_through"
            ? "Sent back: its reply left the work undone."
            : `${item.event} hook: ${item.message}`}
        </div>
      );
  }
}

/** The model's thinking, folded away so the answer and the tool calls stay in view. The one
 * line that shows is where the thinking has got to, so it still reads as progress while it
 * streams; opening it shows all of it. */
function Thinking({ text, live }: { text: string; live: boolean }) {
  const latest = lastLine(text);
  const { thinking } = usePrefs();
  return (
    <details className="thinking" open={thinking === "open" || undefined}>
      <summary>
        <span className={`thinking-label ${live ? "shimmer" : ""}`}>{live ? "Thinking" : "Thought"}</span>
        <span className="thinking-latest">{latest}</span>
      </summary>
      <div className="model-note">{text.trim()}</div>
    </details>
  );
}

function stateOf(call: ToolCall): { mark: string; tone: string; text: string } {
  const state = call.permission?.state;
  if (state === "asking") return { mark: "?", tone: "tone-ask", text: "waiting for you" };
  if (state === "declined") return { mark: "✕", tone: "tone-bad", text: "you declined" };
  if (state === "unanswered") return { mark: "–", tone: "tone-bad", text: "stopped before you answered" };
  if (state === "denied") {
    const reviewer = call.permission?.reason.startsWith("The reviewer: ");
    return { mark: "✕", tone: "tone-bad", text: reviewer ? "the reviewer refused" : "the policy refused" };
  }
  if (!call.result && call.name === "AskUser") return { mark: "?", tone: "tone-ask", text: "waiting for you" };
  if (!call.result) return { mark: "…", tone: "tone-run", text: "running" };
  const time = call.seconds !== undefined ? `${call.seconds < 1 ? call.seconds.toFixed(2) : call.seconds.toFixed(1)} s` : "";
  const who = state === "allowed" ? "you allowed" : state === "reviewed" ? "reviewed" : "";
  const text = [call.result.isError ? "error" : "", who, time].filter(Boolean).join(" · ");
  return call.result.isError ? { mark: "✕", tone: "tone-bad", text } : { mark: "✓", tone: "tone-ok", text };
}

/** A to-do list update, on one line: how far along it is and the step now in progress. */
function TodoCard({ call }: { call: ToolCall }) {
  const todos = todosOf(call);
  const done = todos.filter((t) => t.status === "completed").length;
  const now = todos.find((t) => t.status === "in_progress");
  const finished = todos.length > 0 && done === todos.length;
  return (
    <details className="tool">
      <summary>
        <span className="tool-mark tone-ok burst-from" aria-hidden="true">
          {finished ? "✓" : "☰"}
          <Burst when={finished} />
        </span>
        <span className="tool-name">To-do</span>
        <span className="tool-arg">{now ? now.content : finished ? "all done" : ""}</span>
        <span className="tool-state">
          {done} of {todos.length} done
        </span>
      </summary>
      <div className="tool-body">
        <TodoList todos={todos} />
      </div>
    </details>
  );
}

export function ToolCard({ call, onAnswer }: { call: ToolCall; onAnswer?: Props["onAnswer"] }) {
  const state = stateOf(call);
  const diff = diffOf(call);
  const asking = call.permission?.state === "asking";
  return (
    <>
      <details
        id={`call-${call.id}`}
        className={`tool ${call.result?.isError ? "tool-error" : ""}`}
        open={Boolean(diff) || asking}
      >
        <summary>
          <span className={`tool-mark ${state.tone}`} aria-hidden="true">
            {state.tone === "tone-run" ? <ZMark size={13} mood={moodOf(phaseOfCall(call))} /> : <span className="tool-mark-glyph">{state.mark}</span>}
          </span>
          <span className="tool-name">{call.name}</span>
          {call.byView && (
            <span className="tool-by" title="Its view made this call; the model didn't see it">
              from its view
            </span>
          )}
          {call.byZwans && (
            <span className="tool-by" title="Zwans did this itself; the model didn't ask for it">
              by Zwans
            </span>
          )}
          <span className="tool-arg" title={keyArgument(call)}>
            {keyArgument(call)}
          </span>
          {diff && <DiffCount diff={diff} />}
          <span className={`tool-state ${state.tone === "tone-bad" ? "status-failed" : ""}`}>{state.text}</span>
        </summary>
        <div className="tool-body">
          {call.permission && call.permission.state !== "asking" && (
            <p className="muted">
              <Ticks text={call.permission.reason} /> ({call.permission.state})
            </p>
          )}
          {call.hooks.map((hook, i) => (
            <p key={i} className="notice notice-warn">
              {hook.event} hook: {hook.message}
            </p>
          ))}
          {writeKind(call) && <p className="muted">{writeKind(call)}</p>}
          {diff ? (
            <DiffBody text={diff} />
          ) : (
            <>
              <div className="label">Input</div>
              <pre>{JSON.stringify(call.args, null, 2)}</pre>
            </>
          )}
          {call.result && !diff && (
            <>
              <div className="label">
                Result{call.result.untrusted ? " (untrusted: from a file, command, web page or server)" : ""}
              </div>
              <pre>{call.result.content}</pre>
            </>
          )}
          {call.result && diff && <p className="muted">{call.result.content}</p>}
          {call.subcalls.length > 0 && (
            <div className="subcalls">
              <div className="label">What the subagent did</div>
              {call.subcalls.map((sub) => (
                <ToolCard key={sub.id} call={sub} onAnswer={onAnswer} />
              ))}
            </div>
          )}
        </div>
      </details>
      {call.result?.media ? (
        <ResultMedia name={call.result.media} />
      ) : call.result?.images ? (
        <ResultImages callId={call.id} count={call.result.images} />
      ) : null}
      {call.result?.app && <AppView view={call.result.app} />}
      {/* A live session shows its questions by the composer, where they can't scroll away. */}
      {asking && call.permission && !onAnswer && <AskBar call={call} />}
    </>
  );
}

export function AskBar({ call, onAnswer }: { call: ToolCall; onAnswer?: Props["onAnswer"] }) {
  const always = call.permission?.rules.join(", ") ?? "";
  return (
    <div className="ask" role="group" aria-label="Permission request">
      <div className="ask-reason">
        <Ticks text={call.permission?.reason ?? ""} />
      </div>
      {onAnswer ? (
        <div className="row">
          <button className="button button-primary" onClick={() => onAnswer(call.id, "once")}>
            Allow once
          </button>
          {canAlwaysAllow(call) && (
            <button className="button" onClick={() => onAnswer(call.id, "always")} title={always}>
              Always allow <span className="mono">{always}</span>
            </button>
          )}
          <button className="button button-danger" onClick={() => onAnswer(call.id, "no")}>
            Deny
          </button>
        </div>
      ) : (
        <p className="muted">Nobody answered.</p>
      )}
    </div>
  );
}
