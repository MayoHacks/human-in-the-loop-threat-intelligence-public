import { act, render } from "@testing-library/react";
import { StrictMode, useRef } from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { ENTRANCE_MAX_ITEMS, useRouteEntrance } from "./useRouteEntrance";

function Rows({ ready, count = 12 }: { ready: boolean; count?: number }) {
  const ref = useRef<HTMLUListElement>(null);
  useRouteEntrance(ref, "li", ready);
  return (
    <ul ref={ref}>
      {Array.from({ length: count }, (_, index) => (
        <li key={index}>row {index}</li>
      ))}
    </ul>
  );
}

afterEach(() => {
  vi.useRealTimers();
});

function marked(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll("[data-enter-i]")).map(
    (node) => node.getAttribute("data-enter-i") ?? "",
  );
}

describe("useRouteEntrance", () => {
  test("marks nothing until the content is ready", () => {
    const { container } = render(<Rows ready={false} />);
    expect(marked(container)).toEqual([]);
  });

  test("marks the first eight items, in order, when the content first appears", () => {
    const { container, rerender } = render(<Rows ready={false} />);
    rerender(<Rows ready />);

    expect(marked(container)).toEqual(
      Array.from({ length: ENTRANCE_MAX_ITEMS }, (_, index) => String(index)),
    );
    const third = container.querySelectorAll("li")[2];
    expect(third?.style.getPropertyValue("--enter-i")).toBe("2");
  });

  test("marks fewer when there are fewer items", () => {
    const { container } = render(<Rows ready count={3} />);
    expect(marked(container)).toEqual(["0", "1", "2"]);
  });

  test("removes each mark when its animation ends", () => {
    const { container } = render(<Rows ready />);
    const first = container.querySelector("li");

    act(() => {
      first?.dispatchEvent(new Event("animationend"));
    });

    expect(first).not.toHaveAttribute("data-enter-i");
    expect(marked(container)).toHaveLength(ENTRANCE_MAX_ITEMS - 1);
  });

  test("drops the marks after a safety delay when no animation ever ends", () => {
    vi.useFakeTimers();
    const { container } = render(<Rows ready />);
    expect(marked(container)).toHaveLength(ENTRANCE_MAX_ITEMS);

    act(() => {
      vi.advanceTimersByTime(2000);
    });

    expect(marked(container)).toEqual([]);
  });

  test("never marks again on a later render, refresh, or readiness change", () => {
    vi.useFakeTimers();
    const { container, rerender } = render(<Rows ready />);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(marked(container)).toEqual([]);

    rerender(<Rows ready={false} />);
    rerender(<Rows ready />);
    rerender(<Rows ready count={20} />);

    expect(marked(container)).toEqual([]);
  });

  test("still plays when StrictMode replays the effect on mount", () => {
    const { container } = render(
      <StrictMode>
        <Rows ready />
      </StrictMode>,
    );
    expect(marked(container).length).toBe(ENTRANCE_MAX_ITEMS);
  });
});
