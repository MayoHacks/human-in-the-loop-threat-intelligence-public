import { type ReactNode, useId, useState } from "react";

/** How many older entries are shown once the history is opened. */
export type ShownCount = 5 | 10 | 25 | "all";

const CHOICES: readonly ShownCount[] = [5, 10, 25, "all"];

interface ListView {
  open: boolean;
  count: ShownCount;
}

const DEFAULT_VIEW: ListView = { open: false, count: 5 };

function storageKey(name: string): string {
  return `list-view:${name}`;
}

// The stored value is a viewing preference (open, and a number), never list contents. Storage can be
// unavailable (private windows, blocked site data); the list then works for this visit only.
function readView(name: string): ListView {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(storageKey(name)) ?? "null");
    if (typeof stored !== "object" || stored === null) return DEFAULT_VIEW;
    const { open, count } = stored as Record<string, unknown>;
    return {
      open: typeof open === "boolean" ? open : DEFAULT_VIEW.open,
      count: CHOICES.find((choice) => choice === count) ?? DEFAULT_VIEW.count,
    };
  } catch {
    return DEFAULT_VIEW;
  }
}

function storeView(name: string, view: ListView): void {
  try {
    window.localStorage.setItem(storageKey(name), JSON.stringify(view));
  } catch {
    // The choice still applies until the page is left.
  }
}

interface ExpandableListProps<T> {
  /** Remembers this list's choices apart from any other list's. */
  name: string;
  /** The word for the entries, in "Previous files". */
  noun: "scans" | "files";
  /** Newest first: the first entry is always shown. */
  items: readonly T[];
  children: (shown: readonly T[]) => ReactNode;
}

/** The newest entry, with the older ones behind a button and as many of them as the person chooses. */
export function ExpandableList<T>({ name, noun, items, children }: ExpandableListProps<T>) {
  const selectId = useId();
  const [view, setView] = useState(() => readView(name));
  const previous = items.slice(1);
  const older = !view.open ? [] : view.count === "all" ? previous : previous.slice(0, view.count);

  function change(next: ListView) {
    setView(next);
    storeView(name, next);
  }

  return (
    <div className="expandable-list">
      {children([...items.slice(0, 1), ...older])}
      {previous.length > 0 && (
        <div className="expandable-list__controls">
          <button
            type="button"
            className="expandable-list__toggle"
            aria-expanded={view.open}
            onClick={() => change({ ...view, open: !view.open })}
          >
            Previous {noun} ({previous.length})
          </button>
          {view.open && (
            <>
              <label htmlFor={selectId}>Previous {noun} shown</label>
              <select
                id={selectId}
                value={view.count}
                onChange={(event) =>
                  change({
                    ...view,
                    count:
                      CHOICES.find((choice) => String(choice) === event.target.value) ?? DEFAULT_VIEW.count,
                  })
                }
              >
                {CHOICES.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice === "all" ? "All" : choice}
                  </option>
                ))}
              </select>
              <span role="status">
                Showing {older.length} of {previous.length}
              </span>
            </>
          )}
        </div>
      )}
    </div>
  );
}
