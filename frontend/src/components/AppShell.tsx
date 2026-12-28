import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation } from "react-router";

import { isDataMode } from "../api/networkMode";
import { usePointerLight } from "../hooks/usePointerLight";
import { RailSlotContext } from "../hooks/useRailSlot";
import { useScanStatus } from "../hooks/useScanStatus";
import { SafetyBanner } from "./SafetyBanner";
import { ThemeControl } from "./ThemeControl";
import { ActiveScanLabel } from "./scan/ActiveScanLabel";

/** Scroll distance (px) after which the sticky header condenses. */
const CONDENSE_AFTER_PX = 8;

/** `page` for the view itself, `true` for a view inside that section. */
function currentIn(path: string, section: string, inside: string): "page" | "true" | undefined {
  if (path === section) return "page";
  return path.startsWith(inside) ? "true" : undefined;
}

/**
 * Folds in the persistent header chrome (safety banner + app header with the theme control) and
 * the routed page content (`<Outlet/>`). Present on every route, including 404. Below the header
 * the side rail holds the two sections and whatever the page adds to it (`RailContent`). The
 * network link follows the same rule as the queue page's label: none while discovery is off. A separate
 * `AppHeader` component was considered and rejected as premature -- the header holds only a title
 * and the theme control.
 *
 * The banner and the header are sticky. Their heights vary (the banner's chips wrap on a phone),
 * so this measures them and publishes `--banner-h` and `--stick-h` on <html>: the header sticks
 * below the banner, and anchored jumps stop below both (`scroll-padding-top` in `base.css`). On a
 * phone the header is not sticky, so only the banner counts toward `--stick-h`.
 */
export function AppShell() {
  const shellRef = useRef<HTMLDivElement>(null);
  const [condensed, setCondensed] = useState(false);
  // The local network view is not synthetic data: it carries its own labels (ADR-0018 amendment).
  const path = useLocation().pathname;
  const localNetwork = path.startsWith("/network");
  const { mode } = useScanStatus();
  const [railSlot, setRailSlot] = useState<HTMLDivElement | null>(null);
  usePointerLight(shellRef);

  useEffect(() => {
    const shell = shellRef.current;
    if (shell === null) {
      return undefined;
    }
    const banner = shell.querySelector<HTMLElement>(".safety-banner");
    const header = shell.querySelector<HTMLElement>(".app-header");
    const root = document.documentElement;

    const measure = () => {
      const bannerHeight = banner?.offsetHeight ?? 0;
      const headerSticks = header !== null && window.getComputedStyle(header).position === "sticky";
      root.style.setProperty("--banner-h", `${bannerHeight}px`);
      root.style.setProperty("--stick-h", `${bannerHeight + (headerSticks ? header.offsetHeight : 0)}px`);
    };
    const onScroll = () => setCondensed(window.scrollY > CONDENSE_AFTER_PX);

    measure();
    onScroll();
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", onScroll, { passive: true });
    // ResizeObserver is absent in some test environments; the resize listener still covers them.
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    if (observer !== null) {
      if (banner !== null) observer.observe(banner);
      if (header !== null) observer.observe(header);
    }

    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", onScroll);
      observer?.disconnect();
      root.style.removeProperty("--banner-h");
      root.style.removeProperty("--stick-h");
    };
  }, []);

  return (
    <div className="app-shell" ref={shellRef}>
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>
      <SafetyBanner variant={localNetwork ? "local-network" : "synthetic"} />
      <header className={condensed ? "app-header app-header--condensed" : "app-header"}>
        <h1 className="app-header__title">
          {localNetwork
            ? "Threat Intelligence Research Dashboard: local network view"
            : "Synthetic Threat Intelligence Research Dashboard"}
        </h1>
        <ActiveScanLabel />
        <ThemeControl />
      </header>
      <div className="app-body">
        <aside className="side-rail" aria-label="Sidebar">
          <div className="side-rail__inner">
            <nav className="side-nav" aria-label="Primary">
              <Link to="/" aria-current={currentIn(path, "/", "/assessments/")}>
                Queue
              </Link>
              {isDataMode(mode ?? undefined) && (
                <Link to="/network" aria-current={currentIn(path, "/network", "/network/")}>
                  Network
                </Link>
              )}
            </nav>
            <div className="side-rail__slot" ref={setRailSlot} />
          </div>
        </aside>
        <main id="main-content" className="app-main" tabIndex={-1}>
          <RailSlotContext.Provider value={railSlot}>
            <Outlet />
          </RailSlotContext.Provider>
        </main>
      </div>
    </div>
  );
}
