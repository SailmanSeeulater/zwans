"use client";

import "@xterm/xterm/css/xterm.css";
import { RotateCcw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { FitAddon } from "@xterm/addon-fit";
import type { ITheme, Terminal } from "@xterm/xterm";
import { terminalSocket } from "@/lib/api";

interface Props {
  sessionId: string;
  /** The session's folder, where the shell starts. */
  folder: string;
  /** Whether its tab is the one showing: it takes the keyboard when it comes into view. */
  shown: boolean;
  /** A command to put at the prompt. */
  typed?: Typed | null;
}

/** A command on its way to the prompt. */
export interface Typed {
  command: string;
  /** What had the keyboard when it was asked for. */
  from: Element | null;
  /** Called once the shell has it, or it can't have it. */
  done: () => void;
}

type Problem = { text: string; retry: boolean } | null;

const RESIZE_DELAY = 80; // ms after the last size change before the shell hears of it
const FIRST_RETRY = 500; // ms; doubles after each failed try
const LAST_RETRY = 10_000;
const TYPE_WAIT = 350; // ms before a command goes to the prompt, and between tries
const TYPE_TRIES = 8;

/**
 * The side pane's Terminal tab: the person's own shell, in the session's folder, as them and
 * outside the sandbox. The server keeps one shell per session while it's open, so leaving the
 * tab, reloading the page or switching sessions only detaches; coming back shows what it
 * printed meanwhile. xterm.js is loaded only once this tab is first opened.
 */
export function TerminalPanel({ sessionId, folder, shown, typed = null }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  const fit = useRef<FitAddon | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const reconnect = useRef<(() => void) | null>(null);
  const [exited, setExited] = useState<number | null | undefined>(undefined); // undefined: still running
  const [problem, setProblem] = useState<Problem>(null);
  const [connected, setConnected] = useState(false);
  // How putting a command at the prompt went: null for no problem, else why it isn't there.
  const [placed, setPlaced] = useState<{ problem: string | null } | null>(null);
  const answer = useRef<((reply: { problem: string | null; busy: boolean }) => void) | null>(null);

  useEffect(() => {
    let disposed = false;
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let resize: ReturnType<typeof setTimeout> | undefined;
    let wait = FIRST_RETRY;
    let gone = false; // the shell exited: don't start another until asked
    const cleanups: (() => void)[] = [];
    const encoder = new TextEncoder();

    const sendBytes = (bytes: Uint8Array) => {
      if (ws?.readyState === WebSocket.OPEN) ws.send(bytes);
    };
    const sendJson = (message: Record<string, unknown>) => {
      if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message));
    };

    const connect = (terminal: Terminal) => {
      clearTimeout(retry);
      ws = terminalSocket(sessionId, terminal.cols, terminal.rows);
      socket.current = ws;
      const mine = ws;
      ws.onmessage = (message) => {
        if (typeof message.data !== "string") {
          terminal.write(new Uint8Array(message.data as ArrayBuffer));
          return;
        }
        let data: { type?: string; code?: unknown; problem?: string | null; busy?: boolean };
        try {
          data = JSON.parse(message.data) as typeof data;
        } catch {
          return;
        }
        if (data.type === "started") {
          // What it printed so far comes next, so start from a clean screen: a reconnect
          // would otherwise show it twice.
          terminal.reset();
          wait = FIRST_RETRY;
          gone = false;
          setExited(undefined);
          setProblem(null);
          setConnected(true);
        } else if (data.type === "typed") {
          answer.current?.({ problem: data.problem ?? null, busy: Boolean(data.busy) });
        } else if (data.type === "exit") {
          gone = true;
          setExited(typeof data.code === "number" ? data.code : null);
        }
      };
      ws.onclose = (event) => {
        if (disposed || socket.current !== mine) return;
        setConnected(false);
        if (event.code === 4403) {
          setProblem({ text: event.reason || "A terminal can't be opened for this session.", retry: false });
          return;
        }
        if (event.code === 4401) {
          setProblem({ text: "The server refused this browser's token.", retry: false });
          return;
        }
        if (event.code === 4429) {
          setProblem({ text: "Too many terminals are open. Close one in another session, then try again.", retry: true });
          return;
        }
        if (gone) return; // the shell ended; Restart starts another
        // A dropped connection, or a session that's being opened again: try again, more slowly each time.
        retry = setTimeout(() => connect(terminal), wait);
        wait = Math.min(wait * 2, LAST_RETRY);
      };
    };

    void (async () => {
      const [{ Terminal }, { FitAddon }] = await Promise.all([import("@xterm/xterm"), import("@xterm/addon-fit")]);
      const element = host.current;
      if (disposed || !element) return;
      const page = getComputedStyle(document.documentElement);
      const terminal = new Terminal({
        fontFamily: page.getPropertyValue("--mono").trim() || "monospace",
        fontSize: 12.5,
        lineHeight: 1.15,
        cursorBlink: true,
        scrollback: 5_000,
        theme: pageTheme(),
      });
      const fitter = new FitAddon();
      terminal.loadAddon(fitter);
      terminal.open(element);
      term.current = terminal;
      fit.current = fitter;
      if (element.clientWidth > 0) fitter.fit();

      // Disposing the terminal removes these listeners too.
      terminal.onData((text) => {
        setPlaced(null); // they've taken it from here
        sendBytes(encoder.encode(text));
      });
      // Some mouse reports are bytes that aren't UTF-8, one to a character.
      terminal.onBinary((text) => sendBytes(Uint8Array.from(text, (c) => c.charCodeAt(0) & 0xff)));
      terminal.onResize(({ cols, rows }) => sendJson({ type: "resize", cols, rows }));

      // The pane's width changes as its edge is dragged and the window resizes: fit the
      // terminal to it once that settles, which tells the shell its new size.
      const observer = new ResizeObserver(() => {
        clearTimeout(resize);
        resize = setTimeout(() => {
          if (element.clientWidth > 0 && element.clientHeight > 0) fitter.fit();
        }, RESIZE_DELAY);
      });
      observer.observe(element);
      cleanups.push(() => observer.disconnect());

      // The colours follow the app's theme when it changes.
      const themes = new MutationObserver(() => {
        terminal.options.theme = pageTheme();
      });
      themes.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      cleanups.push(() => themes.disconnect());

      reconnect.current = () => {
        gone = false;
        wait = FIRST_RETRY;
        setProblem(null);
        if (ws?.readyState === WebSocket.OPEN) sendJson({ type: "restart" });
        else connect(terminal);
      };
      connect(terminal);
    })();

    return () => {
      disposed = true;
      clearTimeout(retry);
      clearTimeout(resize);
      reconnect.current = null;
      socket.current = null;
      if (ws) {
        ws.onclose = null;
        ws.onmessage = null;
        ws.close();
      }
      cleanups.forEach((undo) => undo());
      term.current?.dispose();
      term.current = null;
      fit.current = null;
    };
  }, [sessionId]);

  // Put the command at the prompt once the shell is there and waiting at one. It may still be
  // starting, so it's tried for a few seconds before giving up. It's over only once the shell
  // has answered: a connection that drops first tries again, and nothing is ever typed twice.
  useEffect(() => {
    if (!typed || !connected) return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const send = () => {
      tries += 1;
      socket.current?.send(JSON.stringify({ type: "type", text: typed.command }));
    };
    answer.current = ({ problem, busy }) => {
      if (busy && tries < TYPE_TRIES) {
        timer = setTimeout(send, TYPE_WAIT);
        return;
      }
      setPlaced(problem ? { problem } : { problem: null });
      // The keyboard goes along only if it was left where the press put it. Someone who has
      // gone on to write a message must not have their Return land here.
      const at = document.activeElement;
      const left = !at || at === document.body || at === typed.from || host.current?.contains(at);
      if (!problem && left) term.current?.focus();
      typed.done();
    };
    timer = setTimeout(send, TYPE_WAIT);
    return () => {
      clearTimeout(timer);
      answer.current = null;
    };
  }, [typed, connected]);

  // Coming into view: fit to the space it now has, and take the keyboard.
  useEffect(() => {
    if (!shown) return;
    const frame = requestAnimationFrame(() => {
      const element = host.current;
      if (element && element.clientWidth > 0) fit.current?.fit();
      // Not when its tab was reached from the keyboard (the tab then shows focus): the tab
      // list keeps the arrow keys, and Tab moves into the terminal. A click hands it over.
      const tab = document.activeElement;
      if (!(tab?.closest('[role="tablist"]') && tab.matches(":focus-visible"))) term.current?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [shown]);

  return (
    <div className="term">
      <p className="term-note muted" title={folder}>
        Your shell, in <span className="mono">{folder.split("/").filter(Boolean).at(-1) ?? folder}</span>. It runs as
        you, outside the sandbox.
      </p>
      {exited !== undefined && (
        <div className="term-notice" role="status">
          <span>{exited === null ? "The shell ended." : `The shell ended with exit code ${exited}.`}</span>
          <button className="button button-small" onClick={() => reconnect.current?.()}>
            <RotateCcw size={12} aria-hidden="true" /> Restart
          </button>
        </div>
      )}
      {problem && (
        <div className="term-notice" role="alert">
          <span>{problem.text}</span>
          {problem.retry && (
            <button className="button button-small" onClick={() => reconnect.current?.()}>
              Try again
            </button>
          )}
        </div>
      )}
      {placed && (
        <div className="term-placed" data-state={placed.problem ? "refused" : "there"} role="status">
          {placed.problem === null ? (
            <>
              Yours to run: press <span className="kbd">Return</span>
            </>
          ) : (
            placed.problem
          )}
        </div>
      )}
      <div
        className="term-screen"
        ref={host}
        data-connected={connected || undefined}
        onClick={() => term.current?.focus()}
      />
    </div>
  );
}

/** The terminal's colours, from the page's theme. */
function pageTheme(): ITheme {
  const page = getComputedStyle(document.documentElement);
  const read = (name: string, fallback: string) => page.getPropertyValue(name).trim() || fallback;
  const light = !page.colorScheme.includes("dark");
  const accent = read("--accent", "#0b63ce");
  const theme: ITheme = {
    background: read("--base", light ? "#ffffff" : "#1d1d1f"),
    foreground: read("--ink", light ? "#1d1d1f" : "#f2f2f4"),
    cursor: accent,
    cursorAccent: read("--base", "#ffffff"),
    // The page's own soft accent is too faint to see a selection by.
    selectionBackground: /^#[0-9a-f]{6}$/i.test(accent) ? `${accent}55` : read("--accent-soft", "rgba(11, 99, 206, 0.3)"),
  };
  // xterm's own palette is made for a dark screen: yellow and white vanish on a light one.
  return light ? { ...theme, ...LIGHT_COLORS } : theme;
}

const LIGHT_COLORS: ITheme = {
  black: "#1d1d1f",
  red: "#b3261e",
  green: "#1d7a4c",
  yellow: "#8a5a00",
  blue: "#0b63ce",
  magenta: "#8e3ab5",
  cyan: "#0b7285",
  white: "#6e6e73",
  brightBlack: "#5a5a61",
  brightRed: "#d0352b",
  brightGreen: "#239257",
  brightYellow: "#9c6b00",
  brightBlue: "#2f7de1",
  brightMagenta: "#a24bc9",
  brightCyan: "#11849a",
  brightWhite: "#3a3a3c",
};
