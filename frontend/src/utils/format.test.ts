import { describe, expect, test } from "vitest";

import { formatCompactId, formatScore, formatTimestampLocal, formatTimestampUtc } from "./format";

describe("formatTimestampUtc", () => {
  test("formats a fixed instant deterministically as an explicit UTC string", () => {
    expect(formatTimestampUtc("2026-09-02T14:45:00Z")).toBe("2026-09-02 14:45 UTC");
  });

  test("formats an instant with a non-UTC offset by converting to UTC, not the offset zone", () => {
    // 2026-09-02T10:15:00-04:00 === 2026-09-02T14:15:00Z
    expect(formatTimestampUtc("2026-09-02T10:15:00-04:00")).toBe("2026-09-02 14:15 UTC");
  });

  test("does not depend on the local timezone or Date.now()", () => {
    // Regression guard: this helper must never call `Date.now()` or read
    // any local-timezone-dependent formatting option. Calling it twice for
    // the same fixed input must always produce the same output.
    const first = formatTimestampUtc("2026-01-01T00:00:00Z");
    const second = formatTimestampUtc("2026-01-01T00:00:00Z");
    expect(first).toBe(second);
    expect(first).toBe("2026-01-01 00:00 UTC");
  });
});

describe("formatTimestampLocal", () => {
  test("shows the instant in the given zone with its short name", () => {
    expect(formatTimestampLocal("2026-11-24T01:07:00Z", "America/Chicago")).toBe("2026-11-23 19:07 CST");
    expect(formatTimestampLocal("2026-07-01T17:00:00Z", "America/Chicago")).toBe("2026-07-01 12:00 CDT");
  });

  test("shows midnight as 00:00, not 24:00", () => {
    expect(formatTimestampLocal("2026-11-24T06:00:00Z", "America/Chicago")).toBe("2026-11-24 00:00 CST");
  });

  test("uses the system zone when none is given", () => {
    const system = Intl.DateTimeFormat().resolvedOptions().timeZone;
    expect(formatTimestampLocal("2026-11-24T01:07:00Z")).toBe(
      formatTimestampLocal("2026-11-24T01:07:00Z", system),
    );
  });
});

describe("formatScore", () => {
  test("formats a score with a fixed 2 decimal places, never a percentage", () => {
    expect(formatScore(0.62)).toBe("0.62");
    expect(formatScore(0)).toBe("0.00");
    expect(formatScore(1)).toBe("1.00");
    expect(formatScore(0.5)).toBe("0.50");
  });

  test("never renders a % sign", () => {
    expect(formatScore(0.99)).not.toMatch(/%/);
  });
});

describe("formatCompactId", () => {
  test("returns the first 8 characters of a UUID string", () => {
    expect(formatCompactId("11111111-2222-3333-4444-555555555555")).toBe("11111111");
  });

  test("returns the whole string unchanged if shorter than 8 characters", () => {
    expect(formatCompactId("abc")).toBe("abc");
  });
});
