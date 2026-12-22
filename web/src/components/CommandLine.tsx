"use client";

import { SquareTerminal } from "lucide-react";
import { createContext, useContext } from "react";
import { commandParts, typable, unusual } from "@/lib/command";
import { CopyButton } from "./Actions";

/** Puts a command at the prompt of the session's Terminal tab, for the person to run with
 * Return. Null where there's no terminal: a chat, the demo, or a page that isn't a session. */
export const TypeInTerminal = createContext<((command: string) => void) | null>(null);

/**
 * A command for the person to run, on a line of its own: what to type, a button that copies
 * it and, in a session with a terminal, one that puts it there. It's never run for them: a
 * command in a reply is the model's words, and Return stays theirs to press.
 */
export function CommandLine({ command }: { command: string }) {
  const type = useContext(TypeInTerminal);
  const odd = unusual(command);
  return (
    <div className="cmd" role="group" aria-label="Command to run">
      <span className="cmd-prompt" aria-hidden="true">
        ❯
      </span>
      <code className="cmd-text">
        {commandParts(command).map((part, i) => (
          <span key={i} data-part={part.kind}>
            {part.text}
          </span>
        ))}
        {odd.length > 0 && (
          <span className="cmd-odd">
            Not plain letters: {odd.slice(0, 6).join(" ")} — check it&apos;s what it looks like.
          </span>
        )}
      </code>
      <span className="cmd-actions">
        <CopyButton text={command} label="Copy the command" />
        {type && typable(command) && (
          <button
            type="button"
            className="cmd-type"
            onClick={() => type(command)}
            aria-label="Put it in your terminal"
            title="Put it at your terminal's prompt. It runs when you press Return."
          >
            <SquareTerminal size={13} aria-hidden="true" />
            <span className="cmd-type-label">Terminal</span>
          </button>
        )}
      </span>
    </div>
  );
}
