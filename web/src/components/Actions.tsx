"use client";

import { ArrowDown, Check, Copy, Keyboard, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useIsMac } from "@/lib/platform";

/** Puts text on the clipboard. Off this machine the page comes over plain HTTP, where a browser
 * keeps its clipboard from pages, so there it's selected and copied the old way. */
async function copy(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const back = document.activeElement as HTMLElement | null;
    const field = document.createElement("textarea");
    field.value = text;
    field.style.cssText = "position:fixed;opacity:0";
    document.body.append(field);
    field.select();
    const done = document.execCommand("copy");
    field.remove();
    back?.focus({ preventScroll: true });
    return done;
  }
}

/** Copies some text, and says so for a moment. */
export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1400);
    return () => clearTimeout(timer);
  }, [copied]);
  return (
    <button
      className="msg-action"
      data-done={copied || undefined}
      onClick={() => {
        void copy(text).then(setCopied);
      }}
      aria-label={copied ? "Copied" : label}
      title={copied ? "Copied" : label}
    >
      {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
    </button>
  );
}

export function ActionButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button className="msg-action" onClick={onClick} aria-label={label} title={label}>
      {children}
    </button>
  );
}

/** Floats above the composer once you've scrolled up, and brings you back down. A dot
 * says there's something new since. */
export function JumpToLatest({ shown, fresh, onJump }: { shown: boolean; fresh: boolean; onJump: () => void }) {
  return (
    <button className="jump-latest" data-shown={shown || undefined} onClick={onJump} tabIndex={shown ? 0 : -1} aria-hidden={!shown}>
      {fresh && <span className="jump-latest-dot" aria-hidden="true" />}
      <ArrowDown size={13} aria-hidden="true" />
      {fresh ? "New below" : "Jump to latest"}
    </button>
  );
}

const SHORTCUTS: { key: string; what: string; mod?: boolean }[] = [
  { key: "K", mod: true, what: "Search and commands" },
  { key: "Enter", what: "Send (with Shift, a new line)" },
  { key: "Esc", what: "Stop the turn that's running" },
  { key: "/", what: "Go to the message box" },
  { key: "J", what: "Jump to the latest message" },
  { key: "B", mod: true, what: "Show or hide the sidebar" },
  { key: "\\", mod: true, what: "Show or hide the side pane" },
  { key: "?", what: "These shortcuts" },
];

/** The keyboard shortcuts, opened with "?" anywhere outside a text field. While they show, a
 * key that's pressed goes down on the sheet too, so they can be tried. */
export function ShortcutHelp() {
  const mac = useIsMac();
  const [open, setOpen] = useState(false);
  const [down, setDown] = useState<string | null>(null);
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onOpen = () => setOpen(true);
    window.addEventListener("zwans:shortcuts", onOpen);
    return () => window.removeEventListener("zwans:shortcuts", onOpen);
  }, []);
  useEffect(() => {
    if (open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "?" || typing(event)) return;
      event.preventDefault();
      setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const back = document.activeElement as HTMLElement | null;
    sheet.current?.focus();
    const close = () => {
      setOpen(false);
      setDown(null);
    };
    // Before anything behind the sheet: Escape here mustn't also stop a turn, nor "/" leave it.
    const onKey = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      if (mod && event.key.toLowerCase() === "k") return close(); // the palette takes over
      const known = SHORTCUTS.find((s) => s.key.toLowerCase() === event.key.toLowerCase() && Boolean(s.mod) === mod);
      if (known) setDown(known.key);
      if (event.key === "Escape" || event.key === "?") {
        event.preventDefault();
        event.stopImmediatePropagation();
        close();
      } else if (event.key === "Tab") {
        event.preventDefault(); // Close is the only thing to go to
        sheet.current?.querySelector("button")?.focus();
      } else if (!mod) {
        event.stopImmediatePropagation();
      }
    };
    const onUp = () => setDown(null);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("keyup", onUp, true);
    window.addEventListener("blur", onUp);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("keyup", onUp, true);
      window.removeEventListener("blur", onUp);
      if (document.activeElement === document.body || !document.activeElement) back?.focus?.();
    };
  }, [open]);
  if (!open) return null;
  return (
    <div className="shortcuts-backdrop" onClick={() => setOpen(false)}>
      <div ref={sheet} className="shortcuts glass" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" tabIndex={-1} onClick={(e) => e.stopPropagation()}>
        <div className="shortcuts-head">
          <Keyboard size={16} aria-hidden="true" />
          <strong>Keyboard shortcuts</strong>
          <span className="shortcuts-try">Press one</span>
          <button className="msg-action" onClick={() => setOpen(false)} aria-label="Close">
            <X size={14} aria-hidden="true" />
          </button>
        </div>
        <dl>
          {SHORTCUTS.map(({ key, what, mod }) => (
            <div key={key} className="shortcut-row" data-down={down === key || undefined}>
              <dt>
                {mod && <span className="keycap">{mac ? "⌘" : "Ctrl"}</span>}
                <span className="keycap">{key}</span>
              </dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

/** Arrow keys within a set of choices (role="radiogroup"): to the next one, which chooses it,
 * as the browser's own radio buttons do. Only the chosen one is in the tab order. */
export function radioKeys(event: React.KeyboardEvent<HTMLElement>) {
  const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 0;
  const choices = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]')];
  const at = choices.indexOf(document.activeElement as HTMLElement);
  if (!step || at < 0) return;
  event.preventDefault();
  const next = choices[(at + step + choices.length) % choices.length]!;
  next.focus();
  next.click();
}

/** Whether a key press is typing into something, which shortcuts leave alone. */
export function typing(event: KeyboardEvent): boolean {
  const target = event.target as HTMLElement | null;
  if (!target) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}
