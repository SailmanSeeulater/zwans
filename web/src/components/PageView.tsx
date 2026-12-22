"use client";

import { ArrowLeft, ArrowRight, ExternalLink, Globe, Radio, RotateCw, X } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore, type RefObject } from "react";
import { tabLabel, toUrl, type PageTab } from "@/lib/pane";
import {
  BROWSE_PARTITION,
  canBrowse,
  loadFailure,
  type FailEvent,
  type NavigateEvent,
  type TitleEvent,
  type WebviewElement,
} from "@/lib/webview";

interface Props {
  page: PageTab;
  hidden: boolean;
  onUrl: (url: string) => void;
  onLive: (live: boolean) => void;
  fileChanges: number;
}

const LIVE_DELAY = 700; // ms after the last change before a live page reloads
// Where dev servers usually are, to save typing one.
const USUAL = ["localhost:3000", "localhost:5173", "localhost:8000", "localhost:8080"];

// Whether this is the desktop app never changes while the page is open; asking through
// useSyncExternalStore keeps the server's render (false) and the first client render apart.
const never = () => () => {};
const notOnServer = () => false;

/**
 * A page opened in a side pane tab. In a browser it is an iframe, which some sites refuse to
 * show in. In the desktop app it is a <webview>, which loads any site, and gets back and
 * forward buttons since the page can move around on its own.
 */
export function PageView({ page, hidden, onUrl, onLive, fileChanges }: Props) {
  const app = useSyncExternalStore(never, canBrowse, notOnServer);
  const [typed, setTyped] = useState(page.url);
  const [refused, setRefused] = useState(false);
  const [refusals, setRefusals] = useState(0); // each one shakes the address
  const [loads, setLoads] = useState(0); // a new number loads the iframe again
  const [flash, setFlash] = useState(0); // a new number shows the "reloaded" flash
  const [nav, setNav] = useState({ back: false, forward: false });
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  // Which load of the iframe has finished. Its page is another site's, so that's all that's known.
  const [framed, setFramed] = useState("");
  const frame = `${loads} ${page.url}`;
  const busy = app ? loading : Boolean(page.url) && framed !== frame;
  const input = useRef<HTMLInputElement>(null);
  const seen = useRef(fileChanges);
  const view = useRef<WebviewElement>(null);
  const ready = useRef(false); // the webview's methods throw until it has attached and loaded
  const shown = useRef(page.url); // the address the webview is on, or was last sent to
  const reportUrl = useRef(onUrl);
  const hasPage = Boolean(page.url);

  useEffect(() => {
    reportUrl.current = onUrl;
  });

  // A live page reloads a moment after the session changes files, so a dev server without
  // hot reload, or a page that was built again, shows the change.
  useEffect(() => {
    if (fileChanges === seen.current) return;
    seen.current = fileChanges;
    if (!page.live || !page.url) return;
    const reload = setTimeout(() => {
      if (!app) setLoads((n) => n + 1);
      else if (ready.current) view.current?.reload();
      setFlash((n) => n + 1);
    }, LIVE_DELAY);
    return () => clearTimeout(reload);
  }, [fileChanges, page.live, page.url, app]);

  useEffect(() => {
    if (!hidden && !page.url) input.current?.focus();
  }, [hidden, page.url]);

  // What the webview does is heard through its own events: it moves by itself when a link
  // is clicked, so the tab's address follows it rather than the other way round.
  useEffect(() => {
    const guest = view.current;
    if (!app || !guest) return;
    // Any of these events means the page is attached, so its methods work: had dom-ready come
    // before this effect, the buttons would otherwise stay dead.
    const attached = () => {
      ready.current = true;
    };
    const sync = () => {
      if (ready.current) setNav({ back: guest.canGoBack(), forward: guest.canGoForward() });
    };
    const navigated = (event: Event) => {
      const { url, isMainFrame } = event as NavigateEvent;
      if (isMainFrame === false) return;
      attached();
      shown.current = url;
      reportUrl.current(url);
      // Not while someone is typing an address of their own.
      if (document.activeElement !== input.current) setTyped(url);
      setRefused(false);
      sync();
    };
    const titled = (event: Event) => setTitle((event as TitleEvent).title);
    const started = () => {
      setLoading(true);
      setFailure(null);
    };
    const stopped = () => {
      attached();
      setLoading(false);
      sync();
    };
    const failed = (event: Event) => {
      const { errorCode, errorDescription, isMainFrame } = event as FailEvent;
      const text = loadFailure(errorCode, errorDescription, isMainFrame);
      if (text) setFailure(text);
    };
    const domReady = () => {
      attached();
      sync();
    };
    const listeners: [string, (event: Event) => void][] = [
      ["did-navigate", navigated],
      ["did-navigate-in-page", navigated],
      ["page-title-updated", titled],
      ["did-start-loading", started],
      ["did-stop-loading", stopped],
      ["did-fail-load", failed],
      ["dom-ready", domReady],
    ];
    for (const [name, listener] of listeners) guest.addEventListener(name, listener);
    return () => {
      for (const [name, listener] of listeners) guest.removeEventListener(name, listener);
      ready.current = false;
    };
  }, [app, hasPage]);

  // An address the webview didn't report itself (one typed in the box) is sent to it.
  useEffect(() => {
    const guest = view.current;
    if (!app || !guest || !page.url || page.url === shown.current) return;
    shown.current = page.url;
    load(guest, page.url, ready.current);
  }, [app, page.url]);

  const reload = () => {
    if (!app) setLoads((n) => n + 1);
    else if (ready.current) view.current?.reload();
  };

  const go = (address: string) => {
    const url = toUrl(address);
    setRefused(url === null);
    if (url === null) {
      setRefusals((n) => n + 1);
      return;
    }
    setTyped(url);
    if (url !== page.url) onUrl(url);
    else if (app && view.current) load(view.current, url, ready.current);
    else reload();
  };

  const steer = (move: "goBack" | "goForward" | "stop") => {
    if (view.current && ready.current) view.current[move]();
  };

  return (
    <div
      className="pane-page"
      role="tabpanel"
      aria-label={title || tabLabel(page.url)}
      aria-busy={busy || undefined}
      hidden={hidden}
    >
      <form
        className="pane-address"
        data-loading={busy || undefined}
        onSubmit={(event) => {
          event.preventDefault();
          go(typed);
        }}
      >
        {app && hasPage && (
          <>
            <button
              type="button"
              className="button button-quiet icon-button"
              onClick={() => steer("goBack")}
              disabled={!nav.back}
              aria-label="Back"
              title="Back"
            >
              <ArrowLeft size={13} aria-hidden="true" />
            </button>
            <button
              type="button"
              className="button button-quiet icon-button"
              onClick={() => steer("goForward")}
              disabled={!nav.forward}
              aria-label="Forward"
              title="Forward"
            >
              <ArrowRight size={13} aria-hidden="true" />
            </button>
          </>
        )}
        {app && loading ? (
          <button
            type="button"
            className="button button-quiet icon-button"
            onClick={() => steer("stop")}
            aria-label="Stop loading"
            title="Stop loading"
          >
            <X size={13} aria-hidden="true" />
          </button>
        ) : (
          <button
            type="button"
            className="button button-quiet icon-button"
            onClick={reload}
            disabled={!page.url}
            aria-label="Reload"
            title="Reload"
          >
            <RotateCw size={13} aria-hidden="true" />
          </button>
        )}
        <input
          ref={input}
          className="input pane-url"
          data-no={refused ? refusals % 2 : undefined}
          value={typed}
          onChange={(event) => {
            setTyped(event.target.value);
            setRefused(false);
          }}
          placeholder="localhost:3000, or any address"
          aria-label="Address"
          aria-invalid={refused || undefined}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
        />
        <button
          type="button"
          className="button button-quiet icon-button pane-live"
          data-on={page.live || undefined}
          onClick={() => onLive(!page.live)}
          aria-pressed={Boolean(page.live)}
          aria-label="Reload when files change"
          title={page.live ? "Live: reloads when Zwans changes files. Click to stop." : "Reload when Zwans changes files"}
        >
          <Radio size={13} aria-hidden="true" />
          {flash > 0 && page.live && <span key={flash} className="live-ping" aria-hidden="true" />}
        </button>
        {page.url && (
          <a
            className="button button-quiet icon-button"
            href={page.url}
            target="_blank"
            rel="noreferrer"
            aria-label="Open in your browser"
            title="Open in your browser"
          >
            <ExternalLink size={13} aria-hidden="true" />
          </a>
        )}
      </form>
      {refused && (
        <p className="pane-note status-failed" role="alert">
          That isn&apos;t an address. Try something like localhost:3000 or example.com.
        </p>
      )}
      {app && failure && !refused && (
        <p className="pane-note status-failed" role="alert">
          {failure}
        </p>
      )}
      {page.url ? (
        <>
          {flash > 0 && (
            <span key={flash} className="pane-reloaded" aria-hidden="true">
              Reloaded
            </span>
          )}
          {app ? (
            <Guest url={page.url} view={view} title={title || tabLabel(page.url)} />
          ) : (
            <>
              <iframe
                key={loads}
                className="pane-frame"
                src={page.url}
                title={tabLabel(page.url)}
                onLoad={() => setFramed(frame)}
                sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-modals"
                referrerPolicy="no-referrer"
              />
              <p className="pane-note muted" data-early={busy || undefined}>
                Blank? Some sites refuse to show inside another page.{" "}
                <a href={page.url} target="_blank" rel="noreferrer">
                  Open it in your browser
                </a>
                .
              </p>
            </>
          )}
        </>
      ) : (
        <div className="pane-empty muted">
          <Globe size={22} aria-hidden="true" />
          <p>Open a page beside the conversation: the project&apos;s dev server, its docs, a design.</p>
          <div className="pane-usual" role="group" aria-label="Usual dev server addresses">
            {USUAL.map((address) => (
              <button key={address} type="button" className="chip mono" onClick={() => go(address)}>
                {address.replace("localhost", "")}
              </button>
            ))}
          </div>
          <p className="small">A port on this machine, or type any address above.</p>
        </div>
      )}
    </div>
  );
}

/** Load an address in a webview: with loadURL once it's ready, before that through its src. */
function load(guest: WebviewElement, url: string, ready: boolean) {
  // A load that fails is told through did-fail-load; the promise only says so again.
  if (ready) guest.loadURL(url).catch(() => {});
  else if (guest.getAttribute("src") !== url) guest.setAttribute("src", url);
}

/**
 * The <webview> itself. Its src is the first address only: binding src to the tab's address
 * would load the page again each time it moved by itself (its did-navigate sets that
 * address), so later addresses go through loadURL. The partition is also set by the desktop
 * app, which doesn't let a page choose its own.
 */
function Guest({ url, view, title }: { url: string; view: RefObject<WebviewElement | null>; title: string }) {
  const [src] = useState(url);
  return <webview ref={view} className="pane-frame" partition={BROWSE_PARTITION} src={src} title={title} />;
}
