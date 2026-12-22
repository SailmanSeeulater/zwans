import { useEffect, useRef, useState, type RefObject } from "react";

/** Keeps a scrolling box at its end as what's in it grows, unless the reader scrolled up.
 * It watches the content's size, since a reply goes on typing after its last word arrived. */
export function useFollow(box: RefObject<HTMLElement | null>, content: RefObject<HTMLElement | null>) {
  const pinned = useRef(true);
  const [atEnd, setAtEnd] = useState(true);
  useEffect(() => {
    const [outer, inner] = [box.current, content.current];
    if (!outer || !inner) return;
    const follow = () => {
      if (pinned.current) outer.scrollTop = outer.scrollHeight;
      else setAtEnd(outer.scrollHeight - outer.scrollTop - outer.clientHeight < 60);
    };
    const onScroll = () => {
      pinned.current = outer.scrollHeight - outer.scrollTop - outer.clientHeight < 60;
      setAtEnd(pinned.current);
    };
    const sizes = new ResizeObserver(follow);
    sizes.observe(inner);
    sizes.observe(outer);
    outer.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      sizes.disconnect();
      outer.removeEventListener("scroll", onScroll);
    };
  }, [box, content]);
  const toEnd = () => {
    pinned.current = true;
    setAtEnd(true);
    box.current?.scrollTo({ top: box.current.scrollHeight });
  };
  return { atEnd, toEnd };
}
