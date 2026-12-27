import { useEffect, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router";

import { SafetyBanner } from "./SafetyBanner";
import { ThemeControl } from "./ThemeControl";
import { ActiveScanLabel } from "./scan/ActiveScanLabel";

/** Scroll distance (px) after which the sticky header condenses. */
const CONDENSE_AFTER_PX = 8;

/**
 * Folds in the persistent header chrome (safety banner + app header with the theme control) and
 * the routed page content (`<Outlet/>`). Present on every route, including 404. A separate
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
  const localNetwork = useLocation().pathname.startsWith("/network");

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
      <main id="main-content" className="app-main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
