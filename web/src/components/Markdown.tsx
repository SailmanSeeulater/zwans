"use client";

import { Children, createContext, isValidElement, memo, useContext, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { heal } from "@/lib/smooth";
import { Diagram } from "./Diagram";
import { useSmoothText } from "./useSmoothText";

/** Whether the reply is still arriving: a diagram in it waits until it stops changing. */
const Typing = createContext(false);

const PLUGINS = [remarkGfm];
const COMPONENTS = {
  a: ({ children, href }: { children?: ReactNode; href?: string }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
  pre: CodeBlock,
};

/** A fenced block: drawn when it's a ```mermaid diagram, shown as code otherwise. */
function CodeBlock({ children }: { children?: ReactNode }) {
  const typing = useContext(Typing);
  const only = Children.count(children) === 1 ? Children.toArray(children)[0] : null;
  if (isValidElement<{ className?: string; children?: ReactNode }>(only)) {
    const { className, children: code } = only.props;
    if (className?.split(" ").includes("language-mermaid") && typeof code === "string") {
      return <Diagram code={code.replace(/\n$/, "")} typing={typing} />;
    }
  }
  return <pre>{children}</pre>;
}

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
      <Typing.Provider value={typing}>
        <Markdown text={typing ? heal(text.slice(0, shown)) : text} />
      </Typing.Provider>
    </div>
  );
}
