// @ts-expect-error -- the frontend intentionally has no @types/node dependency.
import { readFile } from "node:fs/promises";

/** The style files, in the order `src/main.tsx` imports them (cascade order). */
export const STYLE_FILES = [
  "tokens.css",
  "base.css",
  "shell.css",
  "queue.css",
  "detail.css",
  "form.css",
  "console.css",
] as const;

/**
 * Reads every style file and joins them in import order, so a test can assert on a rule
 * without caring which file holds it. jsdom does not apply the stylesheets, so tests that
 * check a rule exists read the source text instead.
 */
export async function readAllStyles(): Promise<string> {
  const parts = await Promise.all(
    STYLE_FILES.map((name) => readFile(`src/styles/${name}`, "utf8")),
  );
  return parts.join("\n");
}
