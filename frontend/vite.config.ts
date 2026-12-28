// `defineConfig` is imported from `vitest/config` (not `vite`) so the
// `test` block below type-checks under `strict: true` -- importing from
// plain `vite` does not know about Vitest's config extension and TypeScript
// rejects `test` as an unknown key.
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // Explicit loopback only -- never `0.0.0.0`/`true`. Matches the exact
    // origin `backend/app/api/app.py`'s CORS allow-list expects
    // (ADR-0018 D9); a silent port rebind here would silently break that
    // exact-origin match, so `strictPort` is a correctness control, not
    // merely a preference.
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // Explicit-over-implicit, matching this project's existing convention
    // (e.g. `REPOSITORY_BACKEND` is never inferred): no `globals: true`.
    globals: false,
    // The 5 s default is too close to what the slower jsdom tests take on a
    // busy Windows machine. A passing test never waits for this limit.
    testTimeout: 30_000,
  },
});
