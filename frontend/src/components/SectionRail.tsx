import { useActiveSection } from "../hooks/useActiveSection";
import type { RailSection } from "../utils/detailSections";

export interface SectionRailProps {
  sections: readonly RailSection[];
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * "On this page": a rail of the detail page's sections. The section being read is marked
 * `aria-current`, found with an observer (no scroll handler); passed sections are filled. A click
 * jumps to the section, smoothly unless reduced motion is requested; the link keeps its `href`, so
 * it still works without script. No pinning and no scroll hijacking. On a phone the rail becomes a
 * horizontal list (see `detail.css`).
 */
export function SectionRail({ sections }: SectionRailProps) {
  const active = useActiveSection(sections.map((section) => section.id));
  const activeIndex = sections.findIndex((section) => section.id === active);

  return (
    <nav className="section-rail" aria-label="On this page">
      <ol>
        {sections.map((section, position) => (
          <li key={section.id}>
            <a
              href={`#${section.id}`}
              data-index={section.index}
              aria-current={section.id === active ? "true" : undefined}
              className={position < activeIndex ? "is-past" : undefined}
              onClick={(event) => {
                const target = document.getElementById(section.id);
                if (target === null) {
                  return;
                }
                event.preventDefault();
                target.scrollIntoView({
                  block: "start",
                  behavior: prefersReducedMotion() ? "auto" : "smooth",
                });
              }}
            >
              {section.label}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
