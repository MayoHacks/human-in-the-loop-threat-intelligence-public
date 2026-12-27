/// <reference types="vite/client" />

interface ImportMetaEnv {
  /**
   * Base URL of the backend API. Optional -- `src/api/client.ts` falls
   * back to `http://127.0.0.1:8000` when unset. No `.env` file is
   * committed; a developer who wants to override this adds a gitignored
   * `.env.local` (see `*.local` in the repository's root `.gitignore`).
   */
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
