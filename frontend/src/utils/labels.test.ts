import { describe, expect, test } from "vitest";

import { humanizeToken } from "./labels";

describe("humanizeToken", () => {
  test("replaces underscores and capitalizes only the first character", () => {
    expect(humanizeToken("supporting_synthesis")).toBe("Supporting synthesis");
    expect(humanizeToken("already Mixed")).toBe("Already Mixed");
  });

  test("preserves an empty token as empty text", () => {
    expect(humanizeToken("")).toBe("");
  });
});
