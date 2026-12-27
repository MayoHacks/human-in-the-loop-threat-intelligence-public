import { useCallback, useEffect, useState } from "react";

/**
 * The visitor's theme choice. "system" is the default and means "follow the operating system's
 * light or dark setting": no stored value and no `data-theme` attribute on <html>. "light" and
 * "dark" force a theme. The choice is a per-viewer convenience kept in `localStorage`; every
 * read and write is wrapped so the page works normally when storage is unavailable (private
 * windows, blocked site data). No cookies and no server round trip. The inline script in
 * `index.html` applies a stored choice before first paint to avoid a flash.
 */
export type ThemeChoice = "system" | "light" | "dark";

export const THEME_STORAGE_KEY = "theme-choice";

export function readStoredTheme(): ThemeChoice {
  try {
    const value = window.localStorage.getItem(THEME_STORAGE_KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

function storeTheme(choice: ThemeChoice): void {
  try {
    if (choice === "system") {
      window.localStorage.removeItem(THEME_STORAGE_KEY);
    } else {
      window.localStorage.setItem(THEME_STORAGE_KEY, choice);
    }
  } catch {
    // Storage is a convenience only; the choice still applies for this visit.
  }
}

export function applyTheme(choice: ThemeChoice): void {
  const root = document.documentElement;
  if (choice === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", choice);
  }
}

export function useTheme(): { choice: ThemeChoice; select: (choice: ThemeChoice) => void } {
  const [choice, setChoice] = useState<ThemeChoice>(readStoredTheme);

  useEffect(() => {
    applyTheme(choice);
  }, [choice]);

  const select = useCallback((next: ThemeChoice) => {
    storeTheme(next);
    setChoice(next);
  }, []);

  return { choice, select };
}
