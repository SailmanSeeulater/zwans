"use client";

import { ChevronLeft } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent as KeyEvent } from "react";
import type { SessionStatus } from "@/lib/api";
import type { UnderTheHood } from "@/lib/calls";
import type { RawEvent } from "@/lib/events";
import { ZMark } from "../Working";
import { CompactionTab } from "./CompactionTab";
import { ContextMap } from "./ContextMap";
import { CostCache } from "./CostCache";
import { RawRequest } from "./RawRequest";
import { Waterfall } from "./Waterfall";

export const TABS = [
  { id: "context", label: "Context", name: "Context map", about: "What the request held, and what came from the cache" },
  { id: "calls", label: "Calls", name: "Calls waterfall", about: "Every model call in a turn, on a timeline" },
  { id: "request", label: "Request", name: "Raw request", about: "The last request, exactly as the API got it" },
  { id: "cost", label: "Cost", name: "Cost and cache", about: "Where the money went, and what the cache saved" },
  { id: "compaction", label: "Compaction", name: "Compaction", about: "When the conversation was summarized, and into what" },
] as const;

export type InspectorTab = (typeof TABS)[number]["id"];

export const isTab = (value: string | null): value is InspectorTab => TABS.some((t) => t.id === value);

export interface InspectorProps {
  sessionId: string;
  status: SessionStatus | null;
  events: RawEvent[];
  data: UnderTheHood;
}

interface Props extends InspectorProps {
  tab: InspectorTab;
  onTab: (tab: InspectorTab) => void;
  onClose: () => void;
}

/** The full-screen inspector: the session's machinery, one view per tab. */
export function Inspector({ tab, onTab, onClose, ...props }: Props) {
  // Esc goes back, and only that: heard first and claimed here, or the session under this,
  // which is still listening, would take it to mean stop the turn that's running.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (document.querySelector("[data-palette-open], [role='dialog'], dialog[open]")) return;
      event.preventDefault();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  // A view comes in from the side its tab is on.
  const at = TABS.findIndex((t) => t.id === tab);
  const [was, setWas] = useState({ at, from: 0 });
  if (was.at !== at) setWas({ at, from: Math.sign(at - was.at) });

  const views = useRef<HTMLElement>(null);
  useEffect(() => {
    // In a narrow bar the views scroll sideways: the one showing stays in sight.
    const on = views.current?.querySelector<HTMLElement>("[aria-current]");
    if (on && views.current) views.current.scrollLeft = on.offsetLeft - (views.current.clientWidth - on.offsetWidth) / 2;
  }, [tab]);
  const onArrow = (event: KeyEvent<HTMLElement>) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const next = (at + step + TABS.length) % TABS.length;
    onTab(TABS[next]!.id);
    views.current?.querySelectorAll<HTMLElement>("button")[next]?.focus();
  };

  return (
    <div className="inspect">
      <header className="session-head glass">
        <button className="button button-quiet inspect-back" onClick={onClose} title="Back to the conversation (Esc)">
          <ChevronLeft size={16} aria-hidden="true" />
          <span>{props.status?.title || "Session"}</span>
        </button>
        <nav className="segmented" aria-label="Inspector views" ref={views} onKeyDown={onArrow}>
          {TABS.map((t) => (
            <button key={t.id} aria-current={tab === t.id ? "page" : undefined} onClick={() => onTab(t.id)} title={t.about}>
              {t.label}
            </button>
          ))}
        </nav>
        <span style={{ flex: 1 }} />
        {props.status?.running && (
          <span className="pill inspect-live">
            <ZMark size={11} /> Live
          </span>
        )}
      </header>
      <div className="inspect-body" key={tab} style={{ "--from": was.from } as React.CSSProperties}>
        {tab === "context" && <ContextMap {...props} />}
        {tab === "calls" && <Waterfall {...props} />}
        {tab === "request" && <RawRequest {...props} />}
        {tab === "cost" && <CostCache {...props} />}
        {tab === "compaction" && <CompactionTab {...props} />}
      </div>
    </div>
  );
}

/** A tab with nothing to show yet. */
export function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="panel glass muted inspect-empty">
      <ZMark size={18} mood="still" />
      <p>{children}</p>
    </div>
  );
}
