"use client";

import { useCallback, useEffect, useState } from "react";
import { api, readToken, TOKEN_EVENT } from "@/lib/api";
import { CommandLine } from "./CommandLine";

/** Load one API path, with a way to load it again. `null` waits without loading. With
 * `everyMs`, it loads again on that interval while the page is visible. */
export function useApi<T>(path: string | null, everyMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (path === null) return;
    let stale = false;
    api<T>(path)
      .then((result) => {
        if (!stale) {
          setData(result);
          setError(null);
        }
      })
      .catch((err: unknown) => {
        if (!stale) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      stale = true;
    };
  }, [path, version]);

  useEffect(() => {
    if (path === null || !everyMs) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") setVersion((v) => v + 1);
    }, everyMs);
    return () => clearInterval(timer);
  }, [path, everyMs]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { data, error, reload };
}

/** Whether this browser has the server's token yet. Unknown (null) until mounted. */
export function useHasToken(): boolean | null {
  const [has, setHas] = useState<boolean | null>(null);
  useEffect(() => {
    // Reads the URL and localStorage, which only exist in the browser.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setHas(Boolean(readToken()));
    // The link pasted into a tab that's already open changes only the hash, and a token
    // the server refused is forgotten.
    const check = () => setHas(Boolean(readToken()));
    window.addEventListener("hashchange", check);
    window.addEventListener(TOKEN_EVENT, check);
    return () => {
      window.removeEventListener("hashchange", check);
      window.removeEventListener(TOKEN_EVENT, check);
    };
  }, []);
  return has;
}

export function TokenMissing() {
  return (
    <div className="notice">
      This browser doesn&apos;t have the server&apos;s current token: it makes a new one each time it starts. Open the
      link it printed, or start it again for a new one.
      <CommandLine command="zwans serve" />
    </div>
  );
}
