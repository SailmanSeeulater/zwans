/** Something that opens where it is. It grows from nothing to its content's height, and while
 * it's shut nothing in it can be reached with the keyboard. The button that opens it names
 * it with aria-controls and says whether it's open with aria-expanded. */
export function Reveal({ id, open, children }: { id: string; open: boolean; children: React.ReactNode }) {
  return (
    <div className="reveal" id={id} data-open={open || undefined}>
      <div className="reveal-in" inert={!open}>
        {children}
      </div>
    </div>
  );
}
