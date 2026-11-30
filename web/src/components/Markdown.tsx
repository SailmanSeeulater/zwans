"use client";

import { memo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { heal } from "@/lib/smooth";
import { useSmoothText } from "./useSmoothText";

const PLUGINS = [remarkGfm];
const COMPONENTS = {
  a: ({ children, href }: { children?: React.ReactNode; href?: string }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
};

/**
 * The model's reply as formatted text. Raw HTML in it stays text, and links open elsewhere.
 * Memoized: a finished reply isn't parsed again each time something else arrives.
 */
export const Markdown = memo(function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS}>
        {text}
      </ReactMarkdown>
    </div>
  );
});

/**
 * A reply that may still be arriving: shown at an even pace rather than in the bursts it
 * comes in, with a caret while it types, and half-written markup shown as it will end up.
 */
export function Reply({ text, streaming }: { text: string; streaming: boolean }) {
  const shown = useSmoothText(text, streaming);
  const typing = streaming || shown < text.length;
  return (
    <div className={typing ? "streaming" : undefined}>
      <Markdown text={typing ? heal(text.slice(0, shown)) : text} />
    </div>
  );
}
