import { type RefObject, useEffect } from "react";

/** The panels the pointer light falls on. The nearest one under the pointer is lit. */
const PANELS = [
  ".side-rail__inner",
  ".counts-strip__item",
  ".assessment-table-wrapper",
  ".connection-status",
  ".network-discovery",
  ".factsheet",
  ".detail-content .page-section",
  ".scan-panel",
  ".topo-filters",
  ".topo-panel",
].join(", ");

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Marks the panel under a mouse pointer with `data-lit` and the pointer's position in it; the
 * glow itself is CSS (`console.css`). Mouse only, and off when reduced motion is requested.
 */
export function usePointerLight(rootRef: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    const root = rootRef.current;
    if (root === null) return undefined;
    let lit: HTMLElement | null = null;

    const clear = () => {
      lit?.removeAttribute("data-lit");
      lit = null;
    };
    const move = (event: PointerEvent) => {
      const target = event.target;
      if (event.pointerType !== "mouse" || !(target instanceof Element) || prefersReducedMotion()) {
        clear();
        return;
      }
      const panel = target.closest<HTMLElement>(PANELS);
      if (panel !== lit) clear();
      if (panel === null) return;
      const box = panel.getBoundingClientRect();
      panel.style.setProperty("--lx", `${event.clientX - box.left}px`);
      panel.style.setProperty("--ly", `${event.clientY - box.top}px`);
      panel.setAttribute("data-lit", "");
      lit = panel;
    };

    // A tap need not move, so it clears the mouse's glow as soon as it lands.
    const down = (event: PointerEvent) => {
      if (event.pointerType !== "mouse") clear();
    };

    root.addEventListener("pointermove", move);
    root.addEventListener("pointerdown", down);
    root.addEventListener("pointerleave", clear);
    return () => {
      root.removeEventListener("pointermove", move);
      root.removeEventListener("pointerdown", down);
      root.removeEventListener("pointerleave", clear);
      clear();
    };
  }, [rootRef]);
}
