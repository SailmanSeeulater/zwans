"use client";

import { BookMarked, BookOpen, ExternalLink, X } from "lucide-react";
import type { StudyInfo } from "@/lib/api";
import type { ToolCall } from "@/lib/events";
import { sourceLink, sourceName, type StudyStep } from "@/lib/study";
import { Burst } from "./Impact";
import { Markdown } from "./Markdown";
import { ZMark } from "./Working";

/** One step of a study on one line: a question put, something learned and where from, or what
 * it all came to. Opens to the rest. */
export function StudyCard({ call, step }: { call: ToolCall; step: StudyStep }) {
  const link = sourceLink(step.source);
  return (
    <details className="tool study-step" id={`call-${call.id}`} data-step={String(call.args.action)}>
      <summary>
        <span className="tool-mark tone-ask burst-from" aria-hidden="true">
          {call.result ? <BookOpen size={13} /> : <ZMark size={13} mood="read" />}
          <Burst when={call.args.action === "finish" && call.result?.isError === false} />
        </span>
        <span className="tool-name">{step.label}</span>
        <span className="study-line">{step.line}</span>
        {step.source && <span className="study-source">{sourceName(step.source)}</span>}
      </summary>
      <div className="tool-body">
        {step.questions.length > 0 && (
          <ol className="study-questions">
            {step.questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ol>
        )}
        {step.text && <Markdown text={step.text} />}
        {step.source && (
          <p className="muted small">
            {link ? (
              <a href={link} target="_blank" rel="noreferrer">
                {link} <ExternalLink size={11} aria-hidden="true" />
              </a>
            ) : (
              <span className="mono">{step.source}</span>
            )}
          </p>
        )}
      </div>
    </details>
  );
}

/** Above the box while something's being learned: a mark for each question, filled as it's
 * answered, and what's been opened. Once it's understood, keeping it is one press. */
export function StudyBar({ study, ready, onKeep, onDismiss }: { study: StudyInfo; ready: boolean; onKeep: () => void; onDismiss: () => void }) {
  const finished = study.status === "finished";
  return (
    <div className="plan-bar study-bar" role="status" aria-label="Study">
      <span className="burst-from">
        {study.kept ? <BookMarked size={15} aria-hidden="true" /> : <BookOpen size={15} aria-hidden="true" />}
        <Burst when={study.kept} />
      </span>
      <span className="plan-bar-text">
        <strong>{study.kept ? "Kept" : finished ? "Learned" : "Learning"}.</strong> {study.topic}{" "}
        <span className="muted">
          {study.kept ? "Later sessions can load it." : `${study.sources} ${study.sources === 1 ? "source" : "sources"} opened.`}
        </span>
      </span>
      {!finished && (
        <span className="study-marks" title={`${study.answered} of ${study.questions} questions answered`}>
          <span className="sr-only">
            {study.answered} of {study.questions} questions answered
          </span>
          {Array.from({ length: study.questions }, (_, i) => (
            <span key={i} data-on={i < study.answered || undefined} aria-hidden="true" />
          ))}
        </span>
      )}
      {finished && (
        <span className="plan-bar-actions">
          {!study.kept && (
            <button className="button button-small" onClick={onKeep} disabled={!ready} title="Save it as a guide that later sessions can load">
              <BookMarked size={12} aria-hidden="true" /> Keep for later
            </button>
          )}
          <button className="button button-quiet icon-button" onClick={onDismiss} aria-label="Put away" title="Put away">
            <X size={13} aria-hidden="true" />
          </button>
        </span>
      )}
    </div>
  );
}
