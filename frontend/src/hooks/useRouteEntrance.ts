import { type RefObject, useEffect, useRef } from "react";

/** At most this many items animate; the rest simply appear. */
export const ENTRANCE_MAX_ITEMS = 8;

/** A safety net: the mark is dropped even if no `animationend` ever fires (reduced motion). */
export const CLEAR_AFTER_MS = 1500;

/**
 * The one-time entrance of a page's first rows or panels (design record, decision log 16).
 *
 * When `ready` first becomes true (the page's content has appeared), the first eight elements
 * under `containerRef` that match `selector` get `data-enter-i` (their position, which sets the
 * stagger in `base.css`). The mark is removed when each animation ends, or after a safety delay,
 * so it can never replay: this runs **once per mounted page**, so a later data refresh, sort,
 * filter, or theme switch (which re-render but do not remount) never animates again. Moving or
 * re-creating rows later does nothing, because only the first run marks elements.
 *
 * With reduced motion, `base.css` turns every animation off; the marks are simply cleared.
 */
export function useRouteEntrance(
  containerRef: RefObject<HTMLElement | null>,
  selector: string,
  ready: boolean,
): void {
  const played = useRef(false);

  useEffect(() => {
    if (!ready || played.current) {
      return undefined;
    }
    const container = containerRef.current;
    if (container === null) {
      return undefined;
    }

    const targets = Array.from(container.querySelectorAll<HTMLElement>(selector)).slice(
      0,
      ENTRANCE_MAX_ITEMS,
    );
    const cleanups = targets.map((node, index) => {
      node.setAttribute("data-enter-i", String(index));
      node.style.setProperty("--enter-i", String(index));
      const clear = () => {
        // The entrance counts as played once an animation ends or the safety delay passes; a cleanup
        // that interrupts it earlier (React StrictMode's replayed effect) leaves it free to run again.
        played.current = true;
        node.removeAttribute("data-enter-i");
        node.style.removeProperty("--enter-i");
        node.removeEventListener("animationend", clear);
      };
      node.addEventListener("animationend", clear);
      const timer = window.setTimeout(clear, CLEAR_AFTER_MS);
      return () => {
        window.clearTimeout(timer);
        node.removeAttribute("data-enter-i");
        node.style.removeProperty("--enter-i");
        node.removeEventListener("animationend", clear);
      };
    });

    return () => {
      cleanups.forEach((cleanup) => cleanup());
    };
  }, [containerRef, selector, ready]);
}
