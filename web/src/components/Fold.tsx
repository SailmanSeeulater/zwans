import { ChevronDown } from "lucide-react";

interface FoldProps {
  open: boolean;
  onToggle: () => void;
  /** The id of the Reveal this opens. */
  controls: string;
  className?: string;
  children: React.ReactNode;
}

/** One line that opens what it's about, in place: its chevron says there is more. */
export function Fold({ open, onToggle, controls, className = "", children }: FoldProps) {
  return (
    <button type="button" className={`fold ${className}`} aria-expanded={open} aria-controls={controls} onClick={onToggle}>
      {children}
      <ChevronDown size={13} className="fold-chev" aria-hidden="true" />
    </button>
  );
}

/** What a Fold opens. It grows from nothing to its content's height, and while it's shut
 * nothing in it can be reached with the keyboard. */
export function Reveal({ id, open, children }: { id: string; open: boolean; children: React.ReactNode }) {
  return (
    <div className="reveal" id={id} data-open={open || undefined}>
      <div className="reveal-in" inert={!open}>
        {children}
      </div>
    </div>
  );
}
