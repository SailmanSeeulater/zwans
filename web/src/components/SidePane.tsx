"use client";

import { Activity, Gauge, GitCompare, Globe, PanelRightClose, Plus, SquareTerminal, X, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode, type RefObject } from "react";
import {
  ACTIVITY,
  CHANGES,
  clampWidth,
  columnShift,
  DEFAULT_WIDTH,
  dragTo,
  HOOD,
  MAX_PAGES,
  MIN_WIDTH,
  tabLabel,
  tabName,
  withNewPage,
  withoutPage,
  type PaneState,
  TERMINAL,
} from "@/lib/pane";
import { lessMotion } from "./inspector/Feel";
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
const LANDS = "cubic-bezier(0.3, 1.35, 0.5, 1)"; // a tab going to its new place, a little past it

/** Where the conversation lies under the pane instead of beside it (globals.css). */
const overlaid = () => window.matchMedia("(max-width: 1100px)").matches;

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
  const drag = useRef<{ startX: number; from: number; next: number; shut: boolean; frame: number } | null>(null);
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

  const { aside, leaving, hide } = useComingAndGoing(() => {
    // Pushed shut, it was drawn at its narrowest on the way: it comes back as it was.
    handle.current?.parentElement?.style.setProperty("--pane-width", `${state.width}px`);
    onChange({ ...state, open: false });
  });
  const tabs = usePlate(active, fixed.map((t) => `${t.id}${t.badge ?? 0}`).join() + state.pages.map((p) => p.id + tabLabel(p.url)).join());

  // A drag writes the width straight to the row's style, once a frame, and React hears of
  // it only when the drag ends: re-rendering the conversation on every pointer event is
  // what makes a resize stutter.
  const row = () => handle.current?.parentElement ?? null;
  // What it measures, which a narrow window can make less than the width that was asked for.
  const shownWidth = () => aside.current?.getBoundingClientRect().width ?? state.width;
  const paint = (width: number) => {
    row()?.style.setProperty("--pane-width", `${width}px`);
    onResizeFrame?.();
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    const session = row();
    if (event.button !== 0 || !session) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    const from = shownWidth();
    drag.current = { startX: event.clientX, from, next: from, shut: false, frame: 0 };
    session.dataset.resizing = "";
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    // The light on the edge keeps beside the pointer.
    const edge = event.currentTarget;
    edge.style.setProperty("--y", `${event.nativeEvent.offsetY}px`);
    const session = row();
    const current = drag.current;
    if (!current || !session) return;
    const { width, stopped, shut } = dragTo(current.from + current.startX - event.clientX, session.clientWidth);
    current.next = width;
    current.shut = shut;
    if (current.frame) return;
    current.frame = requestAnimationFrame(() => {
      current.frame = 0;
      if (drag.current !== current) return;
      paint(current.next);
      edge.toggleAttribute("data-stopped", stopped);
      aside.current?.toggleAttribute("data-shutting", current.shut);
    });
  };

  const endDrag = () => {
    const current = drag.current;
    if (!current) return;
    drag.current = null;
    cancelAnimationFrame(current.frame);
    delete row()?.dataset.resizing;
    handle.current?.removeAttribute("data-stopped");
    // Pushed shut. It hasn't been given a new width.
    if (current.shut) {
      hide();
      return;
    }
    aside.current?.removeAttribute("data-shutting");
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
    const wanted = step === undefined ? DEFAULT_WIDTH : shownWidth() + step;
    onChange({ ...state, width: clampWidth(wanted, session.clientWidth) });
  };

  const show = (active: string) => onChange({ ...state, active });
  const open = () => onChange(withNewPage(state, `p${Date.now().toString(36)}`));
  const setUrl = (id: string, url: string) =>
    onChange({ ...state, pages: state.pages.map((p) => (p.id === id ? { ...p, url } : p)) });
  const setLive = (id: string, live: boolean) =>
    onChange({ ...state, pages: state.pages.map((p) => (p.id === id ? { ...p, live } : p)) });

  const focusTab = (id: string) => tabs.current?.querySelector<HTMLElement>(`button[data-tab="${id}"]`)?.focus();
  // Closing a tab from the keyboard leaves you on the one that shows next, not on nothing.
  const close = (id: string) => {
    const next = withoutPage(state, id);
    onChange(next);
    requestAnimationFrame(() => {
      if (document.activeElement === document.body) focusTab(next.active);
    });
  };

  // Arrow keys move between tabs, as in any tab list, and Delete closes a page's.
  const onTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const ids = [...fixed.map((t) => t.id), ...state.pages.map((p) => p.id)];
    const at = ids.indexOf(active);
    if (event.key === "Delete" && state.pages.some((p) => p.id === active)) {
      event.preventDefault();
      close(active);
      return;
    }
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: ids.length - 1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    const next = ids[(to + ids.length) % ids.length] ?? HOOD;
    show(next);
    focusTab(next);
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
        aria-valuemin={MIN_WIDTH}
        aria-valuemax={Math.max(state.width, 2_000)}
        aria-valuetext={`${state.width} pixels wide`}
        tabIndex={0}
        title="Drag to resize, or all the way to shut it. Double-click to reset."
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onLostPointerCapture={endDrag}
        onDoubleClick={() => onChange({ ...state, width: DEFAULT_WIDTH })}
        onKeyDown={onKeyDown}
      />
      <aside className="pane glass" aria-label="Side pane" ref={aside} data-leaving={leaving || undefined}>
        <div className="pane-bar">
          <div className="pane-tabs" role="tablist" aria-label="Side pane tabs" ref={tabs} onKeyDown={onTabKey}>
            {/* Under the tab that's showing, wherever it goes. */}
            <span className="pane-plate" aria-hidden="true" />
            {fixed.map(({ id, label, Icon, badge = 0, badgeLabel }) => {
              const selected = active === id;
              return (
                <button
                  key={id}
                  role="tab"
                  className="pane-tab pane-tab-fixed"
                  data-tab={id}
                  data-slot={id}
                  data-busy={(id === ACTIVITY && badge > 0) || undefined}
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
              <span key={page.id} className="pane-tab-wrap" data-slot={page.id} data-selected={active === page.id || undefined}>
                <button
                  role="tab"
                  className="pane-tab"
                  data-tab={page.id}
                  aria-selected={active === page.id}
                  tabIndex={active === page.id ? 0 : -1}
                  title={page.url || undefined}
                  onClick={() => show(page.id)}
                  onAuxClick={(event) => event.button === 1 && close(page.id)}
                >
                  <Globe size={12} aria-hidden="true" />
                  <span className="pane-tab-name">{tabName(page.url)}</span>
                </button>
                <button
                  className="pane-tab-close"
                  aria-label={`Close ${tabLabel(page.url)}`}
                  onClick={() => close(page.id)}
                >
                  <X size={12} aria-hidden="true" />
                </button>
              </span>
            ))}
          </div>
          <button
            className="button button-quiet icon-button pane-new"
            onClick={open}
            disabled={state.pages.length >= MAX_PAGES}
            aria-label="Open a page in a new tab"
            title={state.pages.length >= MAX_PAGES ? `${MAX_PAGES} tabs is the most` : "Open a page beside the conversation"}
          >
            <Plus size={14} aria-hidden="true" />
          </button>
          <button
            className="button button-quiet icon-button pane-hide"
            onClick={hide}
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

/**
 * The pane slides out to the window's edge before it goes, and slides back in when it's
 * opened again; it doesn't when the page is only loading. Beside the conversation, whose
 * column moves over as the room comes and goes, both are moved by transform alone, to where
 * the layout then puts them. `gone` is called once it's out.
 */
function useComingAndGoing(gone: () => void) {
  const aside = useRef<HTMLElement>(null);
  const [leaving, setLeaving] = useState(false);
  const last = useRef(gone);
  useEffect(() => {
    last.current = gone;
  });

  const hide = useCallback(() => {
    if (lessMotion()) {
      last.current();
      return;
    }
    if (aside.current) measureShift(aside.current);
    setLeaving(true);
  }, []);

  // Out, then gone. A pane with nothing to play (a hidden window) goes at once.
  useEffect(() => {
    const pane = aside.current;
    if (!leaving || !pane) return;
    let current = true;
    void Promise.allSettled(pane.getAnimations().map((a) => a.finished)).then(() => {
      if (current) last.current();
    });
    return () => {
      current = false;
    };
  }, [leaving]);

  // The row outlives the pane, so it holds that there was one here to come back.
  useLayoutEffect(() => {
    const pane = aside.current;
    const row = pane?.parentElement;
    if (!pane || !row) return;
    if (row.hasAttribute("data-pane-shut")) {
      row.removeAttribute("data-pane-shut");
      measureShift(pane);
      pane.setAttribute("data-arriving", "");
      pane.addEventListener("animationend", (event) => {
        if (event.target === pane) pane.removeAttribute("data-arriving");
      });
    }
    return () => {
      // Another session's pane takes this one's place at once: that isn't shutting it.
      setTimeout(() => {
        if (row.isConnected && !row.querySelector(":scope > .pane")) row.setAttribute("data-pane-shut", "");
      });
    };
  }, []);

  // The shortcut and, over the conversation, Esc shut it this way too, before the session
  // hears of them and takes it away at once.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      const shortcut = (event.metaKey || event.ctrlKey) && event.key === "\\";
      const escape = event.key === "Escape" && overlaid();
      if (event.defaultPrevented || (!shortcut && !escape)) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest?.(".term-screen") || document.querySelector("[data-palette-open], [role='dialog'], dialog[open]")) return;
      event.preventDefault();
      hide();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [hide]);

  return { aside, leaving, hide };
}

/** How far the conversation's column moves as this pane goes, for pane.css. */
function measureShift(pane: HTMLElement) {
  const row = pane.parentElement;
  const main = row?.querySelector<HTMLElement>(".session-main");
  const column = row?.querySelector<HTMLElement>(".session-column");
  if (!row || !main || !column) return;
  const most = parseFloat(getComputedStyle(column).maxWidth) || Infinity;
  row.style.setProperty("--column-shift", `${columnShift(main.clientWidth, pane.offsetWidth, most)}px`);
}

/**
 * Keeps the plate under the tab that's showing. When the tabs change, those that moved start
 * from where they were and land where they are now; the plate goes by its own transition.
 */
function usePlate(active: string, shape: string): RefObject<HTMLDivElement | null> {
  const tabs = useRef<HTMLDivElement>(null);
  const places = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    const list = tabs.current;
    if (!list) return;
    const now = new Map<string, number>();
    for (const tab of list.querySelectorAll<HTMLElement>("[data-slot]")) now.set(tab.dataset.slot!, tab.offsetLeft);
    const still = lessMotion();
    for (const tab of list.querySelectorAll<HTMLElement>("[data-slot]")) {
      const was = places.current.get(tab.dataset.slot!);
      const moved = was === undefined ? 0 : was - tab.offsetLeft;
      if (moved && !still) tab.animate([{ transform: `translateX(${moved}px)` }, { transform: "none" }], { duration: 380, easing: LANDS });
    }
    places.current = now;
    placePlate(list, active);
    // A tab that was scrolled out of sight comes into it.
    const on = list.querySelector<HTMLElement>(`[data-slot="${active}"]`);
    if (!on) return;
    const past = on.offsetLeft + on.offsetWidth - (list.scrollLeft + list.clientWidth);
    const short = list.scrollLeft - on.offsetLeft;
    if (past > 0 || short > 0) list.scrollBy({ left: past > 0 ? past : -short, behavior: still ? "auto" : "smooth" });
  }, [active, shape]);

  // Page tabs give way as the pane narrows, and the plate with them.
  useEffect(() => {
    const list = tabs.current;
    const on = list?.querySelector(`[data-slot="${active}"]`);
    if (!list || !on) return;
    const watch = new ResizeObserver(() => placePlate(list, active));
    watch.observe(on);
    return () => watch.disconnect();
  }, [active]);

  return tabs;
}

function placePlate(list: HTMLElement, active: string) {
  const plate = list.querySelector<HTMLElement>(".pane-plate");
  const on = list.querySelector<HTMLElement>(`[data-slot="${active}"]`);
  if (!plate || !on) return;
  const first = !plate.style.width;
  if (first) plate.style.transition = "none"; // it starts there rather than flying in
  plate.style.translate = `${on.offsetLeft}px 0`;
  plate.style.width = `${on.offsetWidth}px`;
  if (first) requestAnimationFrame(() => plate.style.removeProperty("transition"));
}
