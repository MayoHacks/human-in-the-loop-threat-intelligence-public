import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, test } from "vitest";

import { useDocumentTitle } from "./useDocumentTitle";

describe("useDocumentTitle", () => {
  beforeEach(() => {
    document.title = "Original document title";
  });

  test("sets the title and restores the previous title when unmounted", () => {
    const { unmount } = renderHook(() => useDocumentTitle("Assessment queue | Dashboard"));

    expect(document.title).toBe("Assessment queue | Dashboard");

    unmount();

    expect(document.title).toBe("Original document title");
  });

  test("updates the title when its argument changes", () => {
    const { rerender, unmount } = renderHook(
      ({ title }: { title: string }) => useDocumentTitle(title),
      { initialProps: { title: "Assessment queue | Dashboard" } },
    );

    rerender({ title: "Assessment 12345678 | Dashboard" });

    expect(document.title).toBe("Assessment 12345678 | Dashboard");

    unmount();

    expect(document.title).toBe("Original document title");
  });
});
