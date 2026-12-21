import { afterEach, describe, expect, it, vi } from "vitest";
import { canBrowse, loadFailure } from "./webview";

describe("loadFailure", () => {
  it("says nothing of a load that was only cut short", () => {
    expect(loadFailure(-3, "ERR_ABORTED", true)).toBeNull();
  });

  it("says nothing of a frame inside the page", () => {
    expect(loadFailure(-105, "ERR_NAME_NOT_RESOLVED", false)).toBeNull();
  });

  it("puts the common failures in plain words", () => {
    expect(loadFailure(-102, "ERR_CONNECTION_REFUSED", true)).toMatch(/Is the server running/);
    expect(loadFailure(-105, "ERR_NAME_NOT_RESOLVED", true)).toBe("There's no site at that address.");
  });

  it("names a bad certificate", () => {
    expect(loadFailure(-202, "ERR_CERT_AUTHORITY_INVALID", true)).toMatch(/certificate/);
  });

  it("falls back to Chromium's own name for the rest", () => {
    expect(loadFailure(-999, "net::ERR_SOMETHING_ODD", true)).toBe("The page didn't load (ERR_SOMETHING_ODD).");
    expect(loadFailure(-999, "", true)).toBe("The page didn't load.");
  });
});

describe("canBrowse", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("is false outside the desktop app", () => {
    vi.stubGlobal("window", {});
    expect(canBrowse()).toBe(false);
  });

  it("is false for a desktop app that doesn't say it can", () => {
    vi.stubGlobal("window", { zwansDesktop: { pickFolder: () => Promise.resolve(null) } });
    expect(canBrowse()).toBe(false);
  });

  it("is true when the desktop app says it can", () => {
    vi.stubGlobal("window", { zwansDesktop: { browse: true } });
    expect(canBrowse()).toBe(true);
  });
});
