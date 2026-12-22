"use client";

import { Bell, BellOff, Check, ChevronDown, RotateCcw, Undo2 } from "lucide-react";
import { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { chime } from "@/lib/notify";
import { ACCENTS, DEFAULT_PREFS, savePrefs, type Prefs } from "@/lib/prefs";
import { chooseTheme, pressedAt, spreadFrom, THEMES, type ThemeChoice } from "@/lib/theme";
import { usePrefs } from "@/lib/usePrefs";
import { radioKeys } from "./Actions";
import { DiffCount } from "./Glance";
import { useThemeChoice, useThemeShown } from "./useSidebar";
import { ZMark } from "./Working";

type Option<T extends string> = { id: T; label: string };

/** A row of buttons, one of them chosen. */
function Segmented<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Option<T>[]; onChange: (next: T) => void }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label} onKeyDown={radioKeys}>
      {options.map((option) => (
        <button key={option.id} role="radio" aria-checked={value === option.id} tabIndex={value === option.id ? 0 : -1} onClick={() => onChange(option.id)}>
          {option.label}
        </button>
      ))}
    </div>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (next: boolean) => void }) {
  return (
    <button className="toggle" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}>
      <span className="toggle-knob" />
    </button>
  );
}

/** A set of settings folded to its name and what they're set to now. */
function Fold({ title, now, children }: { title: string; now: string; children: React.ReactNode }) {
  return (
    <details className="fold">
      <summary>
        <span className="fold-title">{title}</span>
        <span className="fold-now">{now}</span>
        <ChevronDown className="fold-chev" size={16} aria-hidden="true" />
      </summary>
      <div className="fold-body">{children}</div>
    </details>
  );
}

/** A theme as a small page in its own colours: a sidebar, a message and a reply. */
function ThemePage({ id }: { id: string }) {
  return (
    <span className="theme-page" data-theme={id}>
      <span className="theme-page-side" />
      <span className="theme-page-said" />
      <span className="theme-page-line" />
      <span className="theme-page-line" />
    </span>
  );
}

function Row({ title, about, stack = false, children }: { title: string; about?: string; stack?: boolean; children: React.ReactNode }) {
  return (
    <div className="settings-row" data-stack={stack || undefined}>
      <div className="settings-row-text">
        <div className="settings-row-title">{title}</div>
        {about && <div className="settings-row-about">{about}</div>}
      </div>
      <div className="settings-row-control">{children}</div>
    </div>
  );
}

/** A few lines of a session, drawn with the real styles, so every choice shows at once. */
function Preview() {
  return (
    <div className="settings-preview" aria-hidden="true">
      <div className="prompt">Fix the failing test in calc.py</div>
      <div className="tool settings-preview-tool">
        <div className="settings-preview-summary">
          <span className="tool-mark tone-ok">✓</span>
          <span className="tool-name">Edit</span>
          <span className="tool-arg">calc.py</span>
          <DiffCount diff={"+    return a + b\n-    return a - b\n+\n"} />
          <span className="tool-state">0.02 s</span>
        </div>
      </div>
      <div className="working" style={{ animation: "none" }}>
        <ZMark />
        <span className="working-verb shimmer">Running the tests</span>
        <span className="working-meta">
          <span>12s</span>
          <span>↓ 1.4k</span>
        </span>
      </div>
    </div>
  );
}

const TEXT_NAMES: Record<Prefs["text"], string> = { small: "Small text", medium: "Medium text", large: "Large text" };
const MODE_NAMES: Record<Prefs["newMode"], string> = { "read-only": "Read-only", ask: "Ask", auto: "Auto" };

export function SettingsView() {
  const prefs = usePrefs();
  const set = (change: Partial<Prefs>) => {
    setBefore(null);
    savePrefs(change);
  };
  const theme = useThemeChoice();
  const themeShown = useThemeShown();
  const [permission, setPermission] = useState<NotificationPermission | "unsupported">("default");
  const [before, setBefore] = useState<{ prefs: Prefs; theme: ThemeChoice } | null>(null); // what a reset took away

  useEffect(() => {
    // Notification only exists in the browser.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPermission(typeof Notification === "undefined" ? "unsupported" : Notification.permission);
  }, []);

  // A change of colours spreads over the page from where it was pressed.
  const recolour = (event: React.MouseEvent, change: () => void) => spreadFrom(pressedAt(event), () => flushSync(change));
  const pickTheme = (event: React.MouseEvent, next: ThemeChoice) => {
    if (next === theme) return;
    recolour(event, () => {
      setBefore(null);
      chooseTheme(next);
    });
  };

  const askToNotify = async () => {
    if (typeof Notification === "undefined") return;
    setPermission(await Notification.requestPermission());
  };

  const changed = theme !== "system" || (Object.keys(DEFAULT_PREFS) as (keyof Prefs)[]).some((key) => prefs[key] !== DEFAULT_PREFS[key]);
  const told = [prefs.notifyDone && "when it finishes", prefs.notifyWaiting && "when it needs you"].filter(Boolean).join(", ");

  return (
    <main className="page settings">
      <h1>Settings</h1>
      <p className="muted">Kept in this browser. Changes show straight away.</p>

      <Preview />

      <div className="theme-grid" role="radiogroup" aria-label="Theme" onKeyDown={radioKeys}>
        <button
          role="radio"
          aria-checked={theme === "system"}
          tabIndex={theme === "system" ? 0 : -1}
          className="theme-card"
          onClick={(e) => pickTheme(e, "system")}
          title="Paper by day, Graphite by night"
        >
          <span className="theme-pages" aria-hidden="true">
            <ThemePage id="paper" />
            <ThemePage id="graphite" />
          </span>
          <span className="theme-card-name">Match system</span>
        </button>
        {THEMES.map((t) => (
          <button
            key={t.id}
            role="radio"
            aria-checked={theme === t.id}
            tabIndex={theme === t.id ? 0 : -1}
            className="theme-card"
            onClick={(e) => pickTheme(e, t.id)}
            title={t.about}
          >
            <span className="theme-pages" aria-hidden="true">
              <ThemePage id={t.id} />
            </span>
            <span className="theme-card-name">{t.name}</span>
          </button>
        ))}
      </div>

      <div className="accent-line">
        <span className="settings-row-title">Accent</span>
        <span key={prefs.accent} className="accent-name">
          {ACCENTS.find((a) => a.id === prefs.accent)?.name}
        </span>
        <div className="accent-row" role="radiogroup" aria-label="Accent" onKeyDown={radioKeys}>
          {ACCENTS.map((a) => (
            <button
              key={a.id}
              role="radio"
              aria-checked={prefs.accent === a.id}
              tabIndex={prefs.accent === a.id ? 0 : -1}
              aria-label={a.name}
              title={a.name}
              className="accent-swatch"
              data-swatch={a.id}
              // Drawn inside the theme's own colours, "Theme's own" is the accent it would give.
              data-theme={a.id === "theme" ? themeShown : undefined}
              onClick={(e) => a.id !== prefs.accent && recolour(e, () => set({ accent: a.id }))}
            >
              {prefs.accent === a.id && <Check size={14} aria-hidden="true" />}
            </button>
          ))}
        </div>
      </div>

      <div className="folds">
        <Fold
          title="Reading"
          now={[TEXT_NAMES[prefs.text], prefs.density, prefs.width === "wide" && "wide", prefs.motion === "reduced" && "no motion", prefs.thinking === "open" && "thinking open"].filter(Boolean).join(", ")}
        >
          <Row title="Text size">
            <Segmented
              label="Text size"
              value={prefs.text}
              options={[
                { id: "small", label: "Small" },
                { id: "medium", label: "Medium" },
                { id: "large", label: "Large" },
              ]}
              onChange={(text) => set({ text })}
            />
          </Row>
          <Row title="Density" about="Compact fits more of a long session on screen.">
            <Segmented
              label="Density"
              value={prefs.density}
              options={[
                { id: "comfortable", label: "Comfortable" },
                { id: "compact", label: "Compact" },
              ]}
              onChange={(density) => set({ density })}
            />
          </Row>
          <Row title="Conversation width">
            <Segmented
              label="Conversation width"
              value={prefs.width}
              options={[
                { id: "normal", label: "Normal" },
                { id: "wide", label: "Wide" },
              ]}
              onChange={(width) => set({ width })}
            />
          </Row>
          <Row title="Thinking" about="The model's thinking, to its latest line or in full.">
            <Segmented
              label="Thinking"
              value={prefs.thinking}
              options={[
                { id: "folded", label: "Folded" },
                { id: "open", label: "Open" },
              ]}
              onChange={(thinking) => set({ thinking })}
            />
          </Row>
          <Row title="Motion" about="System follows your computer's reduce motion setting.">
            <Segmented
              label="Motion"
              value={prefs.motion}
              options={[
                { id: "system", label: "System" },
                { id: "full", label: "On" },
                { id: "reduced", label: "Off" },
              ]}
              onChange={(motion) => set({ motion })}
            />
          </Row>
        </Fold>

        <Fold title="Notifications" now={permission !== "granted" ? (permission === "default" ? "Not allowed yet" : "Off") : told ? told[0]!.toUpperCase() + told.slice(1) : "None"}>
          <Row
            title="Desktop notifications"
            about={
              permission === "granted"
                ? "They only show while Zwans's window isn't the one you're looking at."
                : permission === "denied"
                  ? "Blocked in this browser's site settings."
                  : permission === "unsupported"
                    ? "This browser can't show them."
                    : "Zwans needs your permission first."
            }
          >
            {permission === "granted" ? (
              <span className="pill pill-quiet">
                <Bell size={12} aria-hidden="true" /> Allowed
              </span>
            ) : permission === "default" ? (
              <button className="button" onClick={() => void askToNotify()}>
                <Bell size={14} aria-hidden="true" /> Allow
              </button>
            ) : (
              <span className="pill pill-quiet">
                <BellOff size={12} aria-hidden="true" /> Off
              </span>
            )}
          </Row>
          <Row title="When a turn finishes">
            <Toggle label="Notify when a turn finishes" checked={prefs.notifyDone} onChange={(notifyDone) => set({ notifyDone })} />
          </Row>
          <Row title="When it needs your answer" about="A permission question, or a question from the model.">
            <Toggle label="Notify when it needs your answer" checked={prefs.notifyWaiting} onChange={(notifyWaiting) => set({ notifyWaiting })} />
          </Row>
          <Row title="Sound" about="A soft chime with each one. Turn it on to hear it.">
            <Toggle
              label="Play a sound"
              checked={prefs.sound}
              onChange={(sound) => {
                set({ sound });
                if (sound) chime();
              }}
            />
          </Row>
        </Fold>

        <Fold title="New sessions" now={`${MODE_NAMES[prefs.newMode]}, ${prefs.newModel || "the config's model"}`}>
          <Row title="Start in" about="The permission mode the home screen picks.">
            <Segmented
              label="Start in"
              value={prefs.newMode}
              options={[
                { id: "read-only", label: "Read-only" },
                { id: "ask", label: "Ask" },
                { id: "auto", label: "Auto" },
              ]}
              onChange={(newMode) => set({ newMode })}
            />
          </Row>
          <Row title="Model" about="The last one you picked on the home screen.">
            <div className="row settings-model">
              <span className="pill pill-quiet mono">{prefs.newModel || "from the config"}</span>
              {prefs.newModel && (
                <button className="msg-action" onClick={() => set({ newModel: "" })} aria-label="Use the config's model" title="Use the config's model">
                  <RotateCcw size={13} aria-hidden="true" />
                </button>
              )}
            </div>
          </Row>
        </Fold>
      </div>

      <div className="settings-foot">
        {before ? (
          <button
            className="button button-quiet"
            onClick={(e) =>
              recolour(e, () => {
                savePrefs(before.prefs);
                chooseTheme(before.theme);
                setBefore(null);
              })
            }
          >
            <Undo2 size={14} aria-hidden="true" /> Put mine back
          </button>
        ) : (
          <button
            className="button button-quiet"
            disabled={!changed}
            onClick={(e) =>
              recolour(e, () => {
                setBefore({ prefs, theme });
                savePrefs(DEFAULT_PREFS);
                chooseTheme("system");
              })
            }
          >
            <RotateCcw size={14} aria-hidden="true" /> {changed ? "Reset to defaults" : "All at their defaults"}
          </button>
        )}
      </div>
    </main>
  );
}
