import { type ReactNode, useContext, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { RailSlotContext, useWideLayout } from "../hooks/useRailSlot";

/** A wrapper with no box of its own, so it changes nothing about the layout around it. */
function createHost(): HTMLDivElement {
  const host = document.createElement("div");
  host.className = "rail-host";
  return host;
}

/**
 * Content a page places in the side rail. On a wide screen it is moved there; on a narrow one, or
 * without a rail, it stays where the page put it. The same elements move between the two places
 * when the width changes, so a focused link stays focused.
 */
export function RailContent({ children }: { children: (inRail: boolean) => ReactNode }) {
  const slot = useContext(RailSlotContext);
  const wide = useWideLayout();
  const inRail = slot !== null && wide;
  const home = useRef<HTMLDivElement>(null);
  const [host] = useState(createHost);

  useLayoutEffect(() => {
    const target = inRail ? slot : home.current;
    if (target === null || host.parentNode === target) return;
    // Moving an element takes focus off it, so give it back.
    const focused = document.activeElement;
    target.appendChild(host);
    if (focused instanceof HTMLElement && host.contains(focused)) focused.focus({ preventScroll: true });
  });
  useLayoutEffect(() => () => host.remove(), [host]);

  return (
    <>
      <div className="rail-host" ref={home} />
      {createPortal(children(inRail), host)}
    </>
  );
}
