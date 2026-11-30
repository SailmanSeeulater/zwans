"use client";

import { useEffect, useId, useState } from "react";
import { THEMES } from "@/lib/theme";
import { mermaidSource } from "@/lib/diagram";

/**
 * A ```mermaid block in a reply, drawn as the diagram it describes.
 *
 * The model writes the block, and what it writes can be steered by a page or file it read,
 * so the drawing is held in twice over. Mermaid runs at its strict level, which escapes the
 * labels and drops click handlers, and the SVG it makes is shown as an <img>: a picture
 * can't run scripts or load anything, whatever ended up in it. Mermaid itself (a large
 * library) loads the first time a diagram is drawn.
 *
 * While a reply is still arriving the block is half-written, so it's drawn once it has
 * stopped changing for a moment, and shown as its source until then or if it doesn't parse.
 */
export function Diagram({ code, typing }: { code: string; typing: boolean }) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [drawn, setDrawn] = useState<{ code: string; svg: string; width: number } | null>(null);
  const [failed, setFailed] = useState<{ code: string; message: string } | null>(null);
  const [showSource, setShowSource] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(
      async () => {
        try {
          const svg = await draw(`zwans-diagram-${id}`, code);
          if (!cancelled) setDrawn({ code, svg, width: widthOf(svg) });
        } catch (error) {
          if (!cancelled) setFailed({ code, message: error instanceof Error ? error.message : String(error) });
        }
      },
      typing ? 400 : 0,
    );
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [code, typing, id]);

  const current = drawn?.code === code ? drawn : null;
  const problem = failed?.code === code && !current ? failed.message : null;
  const source = (
    <pre>
      <code className="language-mermaid">{code}</code>
    </pre>
  );
  if (!current) {
    return (
      <div className="diagram diagram-pending">
        {source}
        {problem && !typing && <p className="diagram-error">This diagram didn&apos;t draw: {firstLine(problem)}</p>}
      </div>
    );
  }
  return (
    <figure className="diagram">
      {/* A data: URL of the drawn SVG; as a picture, nothing in it can run. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(current.svg)}`}
        alt="Diagram"
        style={current.width ? { width: current.width, maxWidth: "100%" } : undefined}
      />
      <button className="diagram-toggle" onClick={() => setShowSource((shown) => !shown)}>
        {showSource ? "Hide source" : "Source"}
      </button>
      {showSource && source}
    </figure>
  );
}

let loading: Promise<typeof import("mermaid").default> | null = null;
let theme: "dark" | "default" | null = null;

async function draw(id: string, code: string): Promise<string> {
  loading ??= import("mermaid").then((module) => module.default);
  const mermaid = await loading;
  const wanted = darkTheme() ? "dark" : "default";
  if (theme !== wanted) {
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: wanted,
      htmlLabels: false, // plain SVG text, which a picture shows as well as a page
      flowchart: { htmlLabels: false },
      maxTextSize: 50_000,
      suppressErrorRendering: true, // a diagram that doesn't parse shows its source instead
      fontFamily: "-apple-system, 'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    });
    theme = wanted;
  }
  const source = mermaidSource(code);
  try {
    await mermaid.parse(source); // throws for a diagram that doesn't parse, drawing nothing
    const { svg } = await mermaid.render(id, source);
    return svg;
  } finally {
    // Mermaid draws in a scratch element of its own, which a failed draw can leave behind.
    document.getElementById(`d${id}`)?.remove();
    document.getElementById(id)?.remove();
  }
}

function darkTheme(): boolean {
  const current = document.documentElement.dataset.theme;
  return THEMES.some((t) => t.id === current && t.dark);
}

/** The width Mermaid gave the drawing, so a small one isn't stretched across the reply. */
function widthOf(svg: string): number {
  const found = /max-width:\s*([\d.]+)px/.exec(svg) ?? /viewBox="[\d.\s-]+?\s([\d.]+)\s[\d.]+"/.exec(svg);
  return found ? Math.round(Number(found[1])) : 0;
}

function firstLine(text: string): string {
  return text.split("\n").find((line) => line.trim())?.trim() ?? text;
}
