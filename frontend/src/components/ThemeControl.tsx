import { type ThemeChoice, useTheme } from "../hooks/useTheme";

const OPTIONS: ReadonlyArray<{ value: ThemeChoice; label: string }> = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

/**
 * The header's theme control: System (follow the operating system), Light, or Dark. A group of
 * toggle buttons with `aria-pressed`, keyboard operable, with the pressed one marked by a check
 * and the accent fill (see `shell.css`). It lives in the app shell, so it appears on every route
 * and never alters the safety banner above it.
 */
export function ThemeControl() {
  const { choice, select } = useTheme();

  return (
    <div className="theme-control" role="group" aria-label="Theme">
      <span className="theme-control__label" aria-hidden="true">
        Theme
      </span>
      {OPTIONS.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={choice === option.value}
          onClick={() => select(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
