"use client";

import { ChevronDown, Cpu } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type ModelList, type ModelListing } from "@/lib/api";
import { aboutModel, diskSize, marks, speedOf } from "@/lib/models";
import { CommandLine } from "./CommandLine";

interface Props {
  model: string;
  /** While a turn runs, or for the demo's scripted model. */
  disabled?: boolean;
  /** Take the model that was picked. If it throws, the menu stays open and says why. */
  onChoose: (name: string) => void | Promise<void>;
  onError: (message: string) => void;
}

/** A model's name, and a menu to pick another. A session uses it to switch models. */
export function ModelPicker({ model, disabled = false, onChoose, onError }: Props) {
  const [open, setOpen] = useState(false);
  const [alignRight, setAlignRight] = useState(false); // so the menu stays on screen
  const box = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault(); // it closes the menu; it doesn't also stop a turn
      setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", escape, true);
    };
  }, [open]);

  return (
    <div className="model-picker" ref={box}>
      <button
        type="button"
        className="pill pill-quiet model-button mono"
        onClick={(e) => {
          const left = e.currentTarget.getBoundingClientRect().left;
          setAlignRight(left + MENU_WIDTH + 16 > window.innerWidth);
          setOpen(!open);
        }}
        disabled={disabled}
        aria-expanded={open}
        aria-haspopup="dialog"
        aria-label={`Model: ${model}. Choose another`}
        title={disabled ? "Switch models between turns" : "Choose the model"}
      >
        <Cpu size={12} aria-hidden="true" />
        {model}
        <ChevronDown size={12} aria-hidden="true" />
      </button>
      {open && (
        <div className={`model-menu glass ${alignRight ? "model-menu-right" : ""}`} role="dialog" aria-label="Choose a model">
          <ModelMenu model={model} onChoose={onChoose} onError={onError} onDone={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

interface MenuProps extends Omit<Props, "disabled"> {
  /** After a model was picked, or the current one picked again. */
  onDone: () => void;
  /** Whether it's showing. Something that keeps it mounted while hidden passes this, so the
   * list is asked for ahead of time, and again each time it's shown. */
  open?: boolean;
}

/** The models to pick from: Claude, the models on local servers, or any provider's model
 * typed as provider/model. A local model carries what it is (coder, vision, thinking…) and,
 * when it wouldn't run well on this machine, says so. The session's menu shows it, and the
 * home screen opens it in place. */
export function ModelMenu({ model, onChoose, onError, onDone, open = true }: MenuProps) {
  const [found, setFound] = useState<ModelList | null>(null);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const asked = useRef(false);
  const field = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) field.current?.focus({ preventScroll: true });
    // Once ahead of time, then whenever it's shown: what was listed before stays up meanwhile.
    if (!open && asked.current) return;
    asked.current = true;
    let current = true;
    api<ModelList>("/api/models")
      .then((list) => current && setFound(list))
      .catch((error: unknown) => current && onError(`Couldn't list the models: ${messageOf(error)}`));
    return () => {
      current = false;
    };
  }, [onError, open]);

  const choose = async (name: string) => {
    if (!name.trim() || name === model) return onDone();
    setBusy(true);
    try {
      await onChoose(name.trim());
      setTyped("");
      onDone();
    } catch (error) {
      onError(`Couldn't switch to ${name.trim()}: ${messageOf(error)}`);
    } finally {
      setBusy(false);
    }
  };

  const listMore = async (provider: string) => {
    try {
      const more = await api<ModelList>(`/api/models?provider=${encodeURIComponent(provider)}`);
      const fresh = more.providers[0];
      if (fresh) setFound((was) => was && { ...was, providers: was.providers.map((l) => (l.provider === provider ? fresh : l)) });
    } catch (error) {
      onError(`Couldn't list ${provider}'s models: ${messageOf(error)}`);
    }
  };

  const ready = found?.providers.filter((l) => l.ready) ?? [];
  const notReady = found?.providers.filter((l) => !l.ready) ?? [];
  const pick = found?.pick;
  const hasLocal = ready.some((l) => l.local);

  const option = (listing: ModelListing, name: string) => {
    const details = listing.details?.[name];
    const about = details ? marks(details) : [];
    const size = details?.size ? diskSize(details.size) : "";
    const speed = details?.speed ? speedOf(details.speed) : "";
    // That a model fits goes without saying; that it's tight, slow or too big doesn't.
    const fit = details?.fit && details.fit !== "fits" ? details.fit : "";
    const suits = pick?.use === name;
    return (
      <button
        key={name}
        type="button"
        className={`model-option ${name === model ? "model-current" : ""}`}
        onClick={() => void choose(name)}
        disabled={busy}
        title={[suits ? pick?.why : "", details ? aboutModel(details) : ""].filter(Boolean).join("\n") || undefined}
      >
        <span className="model-name mono">{name}</span>
        {suits && <span className="model-suits">suits this machine</span>}
        {(about.length > 0 || size || speed || fit) && (
          <span className="model-about">
            {[...about, size, speed].filter(Boolean).join(" · ")}
            {fit && <span className="model-fit"> · {fit}</span>}
          </span>
        )}
      </button>
    );
  };

  return (
    <>
      {/* Not a form of its own: on the home screen it sits inside one. */}
      <input
        ref={field}
        className="input mono"
        placeholder="provider/model, as ollama/qwen3:8b"
        aria-label="Model name"
        value={typed}
        onChange={(e) => setTyped(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter") return;
          e.preventDefault();
          void choose(typed);
        }}
        disabled={busy}
      />
      {found === null && <p className="muted small">Asking the providers…</p>}
      {ready.map((listing) => (
        <div key={listing.provider} className="model-group">
          <div className="label">
            {listing.provider} <span className="muted">· {listing.about}</span>
          </div>
          {listing.models.map((name) => option(listing, name))}
          {/* The one in use is never folded away. */}
          {listing.older?.includes(model) && option(listing, model)}
          <OlderModels names={(listing.older ?? []).filter((name) => name !== model)} option={(name) => option(listing, name)} />
          {listing.models.length === 0 && !listing.local && (
            <button type="button" className="button button-quiet small" onClick={() => void listMore(listing.provider)}>
              List its models
            </button>
          )}
        </div>
      ))}
      {pick && pick.pull.length > 0 && (
        <details className="model-group">
          <summary className="muted small">Worth pulling for this machine ({pick.pull.length})</summary>
          {found?.machine && <p className="muted small model-machine">{found.machine.summary}</p>}
          {pick.pull.map((item) => (
            <div key={item.name} className="model-pull" title={item.fit_note}>
              <CommandLine command={`ollama pull ${item.name}`} />
              <span className="model-about">
                {[...item.kinds, diskSize(item.size)].join(" · ")}
                {item.fit !== "fits" && <span className="model-fit"> · {item.fit}</span>}
              </span>
            </div>
          ))}
          {!hasLocal && <p className="muted small">Start Ollama first, then pull one in a terminal.</p>}
        </details>
      )}
      {notReady.length > 0 && (
        <details className="model-group">
          <summary className="muted small">Not set up ({notReady.length})</summary>
          {notReady.map((listing) => (
            <p key={listing.provider} className="muted small">
              <span className="mono">{listing.provider}</span>: {listing.note}
            </p>
          ))}
        </details>
      )}
    </>
  );
}

/** Earlier versions, folded to a line. */
function OlderModels({ names, option }: { names: string[]; option: (name: string) => ReactNode }) {
  if (names.length === 0) return null;
  return (
    <details className="model-older">
      <summary className="muted small">Older versions ({names.length})</summary>
      {names.map(option)}
    </details>
  );
}

const MENU_WIDTH = 380; // .model-menu's width in globals.css

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
