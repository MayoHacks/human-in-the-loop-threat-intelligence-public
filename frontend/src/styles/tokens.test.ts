// @ts-expect-error -- the frontend intentionally has no @types/node dependency.
import { readFile } from "node:fs/promises";
import { describe, expect, test } from "vitest";

/**
 * jsdom applies no stylesheets, so the axe tests cannot judge color contrast. This test reads the
 * token file, takes both themes' values, and computes the WCAG contrast ratio of every text and
 * interface pair the design uses (docs/phase-15/design-spec.md, section 2): text needs 4.5:1,
 * interface parts (the focus ring, control borders, the human-decision rule) need 3:1. It also
 * checks that the dark values under the system media query and under `data-theme="dark"` are the
 * same, so the two cannot drift apart.
 */

type Tokens = Record<string, string>;

function declarations(block: string): Tokens {
  const out: Tokens = {};
  for (const match of block.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) {
    out[match[1] ?? ""] = (match[2] ?? "").trim();
  }
  return out;
}

function between(css: string, opener: RegExp): Tokens {
  const match = opener.exec(css);
  if (match === null) {
    throw new Error(`Block not found: ${opener}`);
  }
  const start = match.index + match[0].length;
  return declarations(css.slice(start, css.indexOf("}", start)));
}

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const h = hex.replace("#", "");
  const [r = 0, g = 0, b = 0] = [0, 2, 4].map((i) => channel(parseInt(h.slice(i, i + 2), 16)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(foreground: string, background: string): number {
  const [a, b] = [luminance(foreground), luminance(background)];
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

// [label, foreground token, background token, minimum ratio]
const PAIRS: ReadonlyArray<readonly [string, string, string, number]> = [
  ["body text on page", "text", "bg", 4.5],
  ["body text on panel", "text", "surface", 4.5],
  ["body text on raised surface", "text", "surface-2", 4.5],
  ["muted text on page", "muted", "bg", 4.5],
  ["muted text on panel", "muted", "surface", 4.5],
  ["muted text on raised surface", "muted", "surface-2", 4.5],
  ["link and accent text on page", "accent", "bg", 4.5],
  ["link and accent text on panel", "accent", "surface", 4.5],
  ["button text on accent", "accent-ink", "accent", 4.5],
  ["banner text on banner", "banner-text", "banner-bg", 4.5],
  ["header title on header", "header-title", "header-bg", 4.5],
  ["low tier text", "low-tx", "low-bg", 4.5],
  ["moderate tier text", "mod-tx", "mod-bg", 4.5],
  ["high tier text", "high-tx", "high-bg", 4.5],
  ["critical tier and error text", "crit-tx", "crit-bg", 4.5],
  ["error text on panel", "crit-tx", "surface", 4.5],
  ["human-decision text on page", "human", "bg", 4.5],
  ["human-decision text on panel", "human", "surface", 4.5],
  ["legacy connection badge text, ok", "low-bd", "low-bg", 4.5],
  ["legacy connection badge text, error", "crit-bd", "crit-bg", 4.5],
  ["focus ring on page", "focus", "bg", 3],
  ["focus ring on panel", "focus", "surface", 3],
  ["control border on page", "border-strong", "bg", 3],
  ["control border on panel", "border-strong", "surface", 3],
  ["human-decision rule on panel", "human", "surface", 3],
  ["low tier name in the side rail", "low-tx", "surface", 4.5],
  ["moderate tier name in the side rail", "mod-tx", "surface", 4.5],
  ["high tier name in the side rail", "high-tx", "surface", 4.5],
];

const TOKEN_NAMES = [
  "bg", "surface", "surface-2", "border", "border-strong", "text", "muted",
  "accent", "accent-ink", "accent-weak", "focus",
  "banner-bg", "banner-border", "banner-text", "header-bg", "header-title", "human",
  "low-bg", "low-bd", "low-tx", "mod-bg", "mod-bd", "mod-tx",
  "high-bg", "high-bd", "high-tx", "crit-bg", "crit-bd", "crit-tx",
];

/** The color a text sits on when the pointer light is strongest over a panel. */
function lit(accent: string, surface: string, strength: number): string {
  const part = (hex: string, i: number) => parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16);
  return `#${[0, 1, 2]
    .map((i) => Math.round(part(accent, i) * strength + part(surface, i) * (1 - strength)))
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("")}`;
}

async function themes() {
  const css = await readFile("src/styles/tokens.css", "utf8");
  return {
    light: between(css, /^:root \{/m),
    systemDark: between(css, /@media \(prefers-color-scheme: dark\) \{\s*:root:not\(\[data-theme\]\) \{/),
    explicitDark: between(css, /:root\[data-theme="dark"\] \{/),
    explicitLight: between(css, /:root\[data-theme="light"\] \{/),
  };
}

describe("theme tokens", () => {
  test("every token is defined in both themes", async () => {
    const { light, explicitDark } = await themes();

    for (const name of TOKEN_NAMES) {
      expect(light[name], `light --${name}`).toMatch(/^#[0-9a-f]{6}$/);
      expect(explicitDark[name], `dark --${name}`).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  test("the system dark values equal the explicit dark values, and explicit light equals the default", async () => {
    const { light, systemDark, explicitDark, explicitLight } = await themes();

    for (const name of TOKEN_NAMES) {
      expect(systemDark[name], `--${name}`).toBe(explicitDark[name]);
      expect(explicitLight[name], `--${name}`).toBe(light[name]);
    }
  });

  test.each(["light", "dark"] as const)(
    "every text pair meets 4.5:1 and every interface pair 3:1 in the %s theme",
    async (name) => {
      const all = await themes();
      const tokens = name === "light" ? all.light : all.explicitDark;

      for (const [label, foreground, background, minimum] of PAIRS) {
        const value = ratio(tokens[foreground] ?? "", tokens[background] ?? "");
        expect(value, `${name}: ${label} (${foreground} on ${background})`).toBeGreaterThanOrEqual(minimum);
      }
    },
  );

  test.each(["light", "dark"] as const)("text stays readable under the pointer light in the %s theme", async (name) => {
    const all = await themes();
    const tokens = name === "light" ? all.light : all.explicitDark;
    const strength = parseFloat(tokens["glow"] ?? "") / 100;
    expect(strength).toBeGreaterThan(0);

    for (const surface of ["surface", "bg"] as const) {
      const background = lit(tokens["accent"] ?? "", tokens[surface] ?? "", strength);
      for (const foreground of ["text", "muted", "accent", "human", "low-tx", "mod-tx", "high-tx", "crit-tx"]) {
        const value = ratio(tokens[foreground] ?? "", background);
        expect(value, `${name}: ${foreground} on lit ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
