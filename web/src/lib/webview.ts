/**
 * Pages in the side pane, as the desktop app shows them: in an Electron <webview> rather
 * than an iframe, so a site that refuses to be framed (X-Frame-Options, CSP frame-ancestors)
 * still loads. A plain browser has no <webview>, and keeps the iframe.
 *
 * React's own types already know the <webview> tag (with partition, src and the rest), so
 * there is nothing to declare for JSX. What they leave out are the methods the element gets
 * in Electron, which are below.
 */

/** The partition every page in the pane browses in: kept apart from the app's own pages,
 * and locked down in desktop/main.cjs. */
export const BROWSE_PARTITION = "persist:zwans-browse";

/** A <webview> element's methods that the pane uses. Each but loadURL throws until the
 * element has sent dom-ready. */
export interface WebviewElement extends HTMLElement {
  loadURL(url: string): Promise<void>;
  getURL(): string;
  getTitle(): string;
  canGoBack(): boolean;
  canGoForward(): boolean;
  goBack(): void;
  goForward(): void;
  reload(): void;
  stop(): void;
}

/** What the <webview> events used here carry, past the Event itself. */
export interface NavigateEvent extends Event {
  url: string;
  isMainFrame?: boolean;
}
export interface TitleEvent extends Event {
  title: string;
}
export interface FailEvent extends Event {
  errorCode: number;
  errorDescription: string;
  validatedURL: string;
  isMainFrame: boolean;
}

/** Whether pages can load in a <webview>: only in the desktop app, which says so. */
export function canBrowse(): boolean {
  if (typeof window === "undefined") return false;
  // Read through a local cast, so this doesn't lean on how api.ts declares the bridge.
  const desktop = (window as { zwansDesktop?: { browse?: unknown } }).zwansDesktop;
  return desktop?.browse === true;
}

/** Chromium's codes for the failures people meet most, in plain words. */
const FAILURES: Record<number, string> = {
  [-102]: "Nothing is answering at that address. Is the server running?",
  [-105]: "There's no site at that address.",
  [-106]: "There's no internet connection.",
  [-109]: "That address can't be reached.",
  [-118]: "The site took too long to answer.",
  [-7]: "The site took too long to answer.",
  [-101]: "The connection was reset.",
  [-100]: "The connection closed before the page arrived.",
  [-324]: "The site sent back nothing.",
};

const ABORTED = -3; // a load cut short by another one, or by Stop: not a failure

/**
 * What to tell someone when a load fails, or null when there's nothing to tell: a load that
 * was only cut short, or one in a frame inside the page rather than the page itself.
 */
export function loadFailure(errorCode: number, description: string, mainFrame: boolean): string | null {
  if (!mainFrame || errorCode === ABORTED || errorCode === 0) return null;
  const known = FAILURES[errorCode];
  if (known) return known;
  // -200 to -299 are certificate errors.
  if (errorCode <= -200 && errorCode > -300) return "The site's certificate isn't valid, so it wasn't loaded.";
  const code = description.replace(/^net::/, "").trim();
  return code ? `The page didn't load (${code}).` : "The page didn't load.";
}
