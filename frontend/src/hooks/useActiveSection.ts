import { useEffect, useState } from "react";

/**
 * The id of the section being read: the last one, in `ids` order, that is inside the reading band
 * near the top of the viewport. Sections nest (the packet holds evidence, narrative, and
 * verification), so the last visible one is the deepest. Uses an `IntersectionObserver` (no scroll
 * handler); where it does not exist (older browsers, jsdom) the first id stays current.
 */
export function useActiveSection(ids: readonly string[]): string | null {
  const [active, setActive] = useState<string | null>(ids[0] ?? null);
  const key = ids.join("|");

  useEffect(() => {
    const list = key === "" ? [] : key.split("|");
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setActive((current) => (current !== null && list.includes(current) ? current : (list[0] ?? null)));
    if (typeof IntersectionObserver === "undefined" || list.length === 0) {
      return undefined;
    }
    const visible = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            visible.add(entry.target.id);
          } else {
            visible.delete(entry.target.id);
          }
        }
        for (let i = list.length - 1; i >= 0; i -= 1) {
          const id = list[i];
          if (id !== undefined && visible.has(id)) {
            setActive(id);
            return;
          }
        }
      },
      { rootMargin: "-25% 0px -60% 0px", threshold: 0 },
    );
    for (const id of list) {
      const node = document.getElementById(id);
      if (node !== null) {
        observer.observe(node);
      }
    }
    return () => observer.disconnect();
  }, [key]);

  return active;
}
