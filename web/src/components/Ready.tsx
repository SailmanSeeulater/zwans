"use client";

import { useEffect, useState, type ReactNode } from "react";
import { ZMark } from "./Working";

/** A form's main button. Pressed before the form is ready it says what's missing, shakes its
 * head and puts the cursor there, where a greyed-out button would leave you to guess. */
export function ReadyButton({ need, field, busy, children }: { need: string | null; field?: string; busy: string | null; children: ReactNode }) {
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!asked) return;
    const timer = setTimeout(() => setAsked(0), 2200);
    return () => clearTimeout(timer);
  }, [asked]);
  const missing = need && !busy;
  return (
    <button
      className={`button ready-button ${missing ? "not-ready" : "button-primary"}`}
      disabled={Boolean(busy)}
      data-asked={missing && asked ? asked % 2 : undefined}
      title={missing ? need : undefined}
      onClick={(e) => {
        if (!missing) return;
        e.preventDefault();
        setAsked((n) => n + 1);
        if (field) document.getElementById(field)?.focus();
      }}
    >
      {busy ? (
        <>
          <ZMark size={14} mood="run" /> {busy}
        </>
      ) : missing && asked ? (
        <span role="status">{need}</span>
      ) : (
        children
      )}
    </button>
  );
}
