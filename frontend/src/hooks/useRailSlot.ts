import { createContext, useSyncExternalStore } from "react";

/** The side rail's content area, published by `AppShell`. Null when a page is shown on its own. */
export const RailSlotContext = createContext<HTMLElement | null>(null);

/** The rail stands beside the page from this width; below it, pages keep their own order. */
const WIDE = "(min-width: 64.01rem)";

function subscribe(listener: () => void): () => void {
  if (typeof window.matchMedia !== "function") return () => {};
  const query = window.matchMedia(WIDE);
  query.addEventListener?.("change", listener);
  return () => query.removeEventListener?.("change", listener);
}

function isWide(): boolean {
  return typeof window.matchMedia !== "function" || window.matchMedia(WIDE).matches;
}

export function useWideLayout(): boolean {
  return useSyncExternalStore(subscribe, isWide);
}
