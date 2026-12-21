"use client";

import { Activity, Gauge, GitCompare, Globe, PanelRightClose, Plus, SquareTerminal, X, type LucideIcon } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from "react";
import {
  ACTIVITY,
  CHANGES,
  clampWidth,
  DEFAULT_WIDTH,
  HOOD,
  MAX_PAGES,
  tabLabel,
  withNewPage,
  withoutPage,
  type PaneState,
  TERMINAL,
} from "@/lib/pane";
import { PageView } from "./PageView";

interface Props {
  state: PaneState;
  onChange: (next: PaneState) => void;
  hood: ReactNode;
  changes: ReactNode;
  activity: ReactNode;
  /** The session's terminal; unset when it can't have one, which hides the tab. */
  terminal?: ReactNode;
  /** How many files the session has changed, for the Changes tab's badge. */
  changed?: number;
  /** How many commands and background jobs are running, for the Activity tab's badge. */
  running?: number;
  /** Goes up whenever the session may have changed files; live pages reload on it. */
  fileChanges?: number;
  /** Called in each frame of a drag, after the width is written, to keep the conversation's place. */
  onResizeFrame?: () => void;
}

const KEY_STEP = 24; // pixels an arrow key moves the edge

interface FixedTab {
  id: string;
  label: string;
  Icon: LucideIcon;
  badge?: number;
  badgeLabel?: string;
}

/**
 * The pane beside the conversation, and the edge that resizes it. Its tabs are Under the
 * hood, Changes, Activity, Terminal, and any pages opened beside the conversation. The fixed
 * tabs are icons, with their name only on the one showing, so all of them fit in a narrow
 * pane. Both elements are children of the session's row, which holds the width as
 * --pane-width.
 */
export function SidePane({
  state,
  onChange,
  hood,
  changes,
  activity,
  terminal,
  changed = 0,
  running = 0,
  fileChanges = 0,
  onResizeFrame,
}: Props) {
  const handle = useRef<HTMLDivElement>(null);
  const drag = useRef<{ startX: number; from: number; next: number; frame: number } | null>(null);
  const tabs = useRef<HTMLDivElement>(null);
  // A session that can't have a terminal shows Under the hood in its place.
  const active = state.active === TERMINAL && !terminal ? HOOD : state.active;
  // The terminal starts its shell only once its tab is first opened, then stays mounted
  // while hidden, so switching tabs keeps it as it was.
  const [terminalOpened, setTerminalOpened] = useState(false);
  if (active === TERMINAL && !terminalOpened) setTerminalOpened(true);
  const fixed: FixedTab[] = [
    { id: HOOD, label: "Under the hood", Icon: Gauge },
    { id: CHANGES, label: "Changes", Icon: GitCompare, badge: changed, badgeLabel: `${changed} files` },
    { id: ACTIVITY, label: "Activity", Icon: Activity, badge: running, badgeLabel: `${running} running` },
    ...(terminal ? [{ id: TERMINAL, label: "Terminal", Icon: SquareTerminal }] : []),
  ];

  // A drag writes the width straight to the row's style, once a frame, and React hears of
  // it only when the drag ends: re-rendering the conversation on every pointer event is
  // what makes a resize stutter.
  const row = () => handle.current?.parentElement ?? null;
  const paint = (width: number) => {
    row()?.style.setProperty("--pane-width", `${width}px`);
    onResizeFrame?.();
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    const session = row();
    if (event.button !== 0 || !session) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    const pane = session.querySelector<HTMLElement>(".pane");
    const from = pane?.getBoundingClientRect().width ?? state.width;
    drag.current = { startX: event.clientX, from, next: from, frame: 0 };
    session.dataset.resizing = "";
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const session = row();
    const current = drag.current;
    if (!current || !session) return;
    current.next = clampWidth(current.from + current.startX - event.clientX, session.clientWidth);
    if (current.frame) return;
    current.frame = requestAnimationFrame(() => {
      current.frame = 0;
      if (drag.current === current) paint(current.next);
    });
  };

  const endDrag = () => {
    const current = drag.current;
    if (!current) return;
    drag.current = null;
    cancelAnimationFrame(current.frame);
    delete row()?.dataset.resizing;
    paint(current.next);
    if (current.next !== state.width) onChange({ ...state, width: current.next });
  };

  useEffect(
    () => () => {
      if (drag.current) cancelAnimationFrame(drag.current.frame);
    },
    [],
  );

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const session = row();
    const step = { ArrowLeft: KEY_STEP, ArrowRight: -KEY_STEP }[event.key];
    if (!session || (step === undefined && event.key !== "Home")) return;
    event.preventDefault();
    const wanted = step === undefined ? DEFAULT_WIDTH : state.width + step;
    onChange({ ...state, width: clampWidth(wanted, session.clientWidth) });
  };

  const show = (active: string) => onChange({ ...state, active });
  const open = () => onChange(withNewPage(state, `p${Date.now().toString(36)}`));
  const setUrl = (id: string, url: string) =>
    onChange({ ...state, pages: state.pages.map((p) => (p.id === id ? { ...p, url } : p)) });
  const setLive = (id: string, live: boolean) =>
    onChange({ ...state, pages: state.pages.map((p) => (p.id === id ? { ...p, live } : p)) });

  // Arrow keys move between tabs, as in any tab list.
  const onTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const ids = [...fixed.map((t) => t.id), ...state.pages.map((p) => p.id)];
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (move === undefined) return;
    event.preventDefault();
    const next = ids[(ids.indexOf(active) + move + ids.length) % ids.length] ?? HOOD;
    show(next);
    tabs.current?.querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus();
  };

  return (
    <>
      <div
        ref={handle}
        className="pane-resizer"
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize the side pane"
        aria-valuenow={state.width}
        tabIndex={0}
        title="Drag to resize. Double-click to reset."
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onLostPointerCapture={endDrag}
        onDoubleClick={() => onChange({ ...state, width: DEFAULT_WIDTH })}
        onKeyDown={onKeyDown}
      />
      <aside className="pane glass" aria-label="Side pane">
        <div className="pane-bar">
          <div className="pane-tabs" role="tablist" aria-label="Side pane tabs" ref={tabs} onKeyDown={onTabKey}>
            {fixed.map(({ id, label, Icon, badge = 0, badgeLabel }) => {
              const selected = active === id;
              return (
                <button
                  key={id}
                  role="tab"
                  className="pane-tab pane-tab-fixed"
                  data-tab={id}
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => show(id)}
                  aria-label={badge > 0 ? `${label}, ${badgeLabel}` : label}
                  title={label}
                >
                  <Icon size={14} aria-hidden="true" />
                  {selected && <span className="pane-tab-label">{label}</span>}
                  {badge > 0 && (
                    <span key={badge} className="pane-tab-badge" data-tab={id} aria-hidden="true">
                      {badge}
                    </span>
                  )}
                </button>
              );
            })}
            {state.pages.map((page) => (
              <span key={page.id} className="pane-tab-wrap" data-selected={active === page.id || undefined}>
                <button
                  role="tab"
                  className="pane-tab"
                  data-tab={page.id}
                  aria-selected={active === page.id}
                  tabIndex={active === page.id ? 0 : -1}
                  title={page.url || undefined}
                  onClick={() => show(page.id)}
                >
                  <Globe size={12} aria-hidden="true" />
                  <span className="pane-tab-name">{tabLabel(page.url)}</span>
                </button>
                <button
                  className="pane-tab-close"
                  aria-label={`Close ${tabLabel(page.url)}`}
                  onClick={() => onChange(withoutPage(state, page.id))}
                >
                  <X size={12} aria-hidden="true" />
                </button>
              </span>
            ))}
          </div>
          <button
            className="button button-quiet icon-button"
            onClick={open}
            disabled={state.pages.length >= MAX_PAGES}
            aria-label="Open a page in a new tab"
            title={state.pages.length >= MAX_PAGES ? `${MAX_PAGES} tabs is the most` : "Open a page beside the conversation"}
          >
            <Plus size={14} aria-hidden="true" />
          </button>
          <button
            className="button button-quiet icon-button"
            onClick={() => onChange({ ...state, open: false })}
            aria-label="Hide the side pane"
            title="Hide the side pane"
          >
            <PanelRightClose size={14} aria-hidden="true" />
          </button>
        </div>
        <div className="pane-body" role="tabpanel" aria-label="Under the hood" hidden={active !== HOOD}>
          {hood}
        </div>
        <div className="pane-body" role="tabpanel" aria-label="Changes" hidden={active !== CHANGES}>
          {changes}
        </div>
        <div className="pane-body" role="tabpanel" aria-label="Activity" hidden={active !== ACTIVITY}>
          {activity}
        </div>
        {terminal && (
          <div className="pane-body pane-terminal" role="tabpanel" aria-label="Terminal" hidden={active !== TERMINAL}>
            {terminalOpened && terminal}
          </div>
        )}
        {/* Every page stays mounted, so switching tabs doesn't reload it. */}
        {state.pages.map((page) => (
          <PageView
            key={page.id}
            page={page}
            hidden={active !== page.id}
            onUrl={(url) => setUrl(page.id, url)}
            onLive={(live) => setLive(page.id, live)}
            fileChanges={fileChanges}
          />
        ))}
      </aside>
    </>
  );
}
