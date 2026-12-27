import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { THEME_STORAGE_KEY, readStoredTheme, useTheme } from "./useTheme";

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("useTheme", () => {
  test("defaults to System: no stored value and no data-theme attribute", () => {
    const { result } = renderHook(() => useTheme());

    expect(result.current.choice).toBe("system");
    expect(document.documentElement).not.toHaveAttribute("data-theme");
  });

  test("applies and stores an explicit choice, and System clears both", () => {
    const { result } = renderHook(() => useTheme());

    act(() => result.current.select("dark"));
    expect(result.current.choice).toBe("dark");
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");

    act(() => result.current.select("light"));
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");

    act(() => result.current.select("system"));
    expect(document.documentElement).not.toHaveAttribute("data-theme");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
  });

  test("restores a stored choice on mount", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");

    const { result } = renderHook(() => useTheme());

    expect(result.current.choice).toBe("dark");
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  });

  test("ignores an unknown stored value", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "purple");

    expect(readStoredTheme()).toBe("system");
  });

  test("still works for the visit when storage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {
      throw new Error("storage blocked");
    });

    const { result } = renderHook(() => useTheme());
    expect(result.current.choice).toBe("system");

    act(() => result.current.select("dark"));
    expect(result.current.choice).toBe("dark");
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");

    act(() => result.current.select("system"));
    expect(document.documentElement).not.toHaveAttribute("data-theme");
  });
});
