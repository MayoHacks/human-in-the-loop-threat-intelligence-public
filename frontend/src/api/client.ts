/**
 * Thin, hand-written `fetch` wrapper (ADR-0018 D18 -- no third-party HTTP
 * client). This is the only place cross-origin requests to the backend API
 * are constructed; every safety property below is enforced here, once, not
 * per-call:
 *
 * - `credentials: "omit"` always, never overridable per call -- matches
 *   the backend's `allow_credentials=False` CORS posture (ADR-0018 D9)
 *   with defense-in-depth on the client side too.
 * - A bounded 10s default timeout via `AbortController`, merged with any
 *   caller-supplied `signal` -- no automatic retry anywhere.
 * - Every non-2xx response and every network/timeout failure is mapped to
 *   a typed `ApiError`, never a raw `fetch` exception or raw response
 *   body.
 *
 * `apiFetch` itself is verb-agnostic in signature (`init?.method` may be
 * any string): it is shared, verb-agnostic transport, not by itself a
 * generalized or unrestricted mutation client. The one and only production
 * mutating caller is `frontend/src/api/reviews.ts::completeHumanReview`,
 * which issues the one approved `POST /assessments/{id}/reviews` request;
 * every other production caller still issues only `GET`. The mechanical,
 * repository-wide enforcement that no other mutating verb or route exists
 * anywhere in production source now lives in `frontend/src/test/
 * architecture/approved-mutation-boundary.test.ts` (superseding the
 * retired, Task-10B-era `no-mutation-boundary.test.ts`, which forbade any
 * mutating call at all) -- that restriction is enforced at the
 * `reviews.ts`/architecture-boundary-test layer, not here. `credentials:
 * "omit"` and the bounded timeout/no-retry behavior below are unchanged by
 * that mutation capability.
 */

const DEFAULT_TIMEOUT_MS = 10_000;

function resolveApiBaseUrl(): URL {
  const raw = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";
  try {
    return new URL(raw);
  } catch {
    // Fail loud, immediately, at module load -- not on the first request
    // (mirrors `app/config.py::get_database_url`'s fail-loud-not-on-
    // first-use pattern on the backend).
    throw new Error(
      `Invalid VITE_API_BASE_URL configuration: ${JSON.stringify(raw)} is not a valid URL.`,
    );
  }
}

// Validated once, at module load.
const API_BASE_URL = resolveApiBaseUrl();

/** The absolute URL of an API path, for a link the browser follows itself (a file download). */
export function apiUrl(path: string): string {
  return new URL(path, API_BASE_URL).toString();
}

/**
 * A bounded, safe-to-render API error. `status`/`code` are `null` for a
 * network or timeout failure (no HTTP response was ever received).
 * `message` is always a short, fixed, non-internal string -- never a raw
 * response body, stack trace, or exception message.
 */
export class ApiError extends Error {
  readonly status: number | null;
  readonly code: string | null;
  readonly details: unknown | null;

  constructor(options: {
    status: number | null;
    code: string | null;
    message: string;
    details?: unknown | null;
  }) {
    super(options.message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.details = options.details ?? null;
  }
}

const GENERIC_NETWORK_ERROR_MESSAGE = "Unable to reach the API. Check your network connection.";
const GENERIC_TIMEOUT_ERROR_MESSAGE = "The API request timed out.";
const GENERIC_NON_JSON_ERROR_MESSAGE = "The API returned an unexpected response.";

/** Shape of this backend's sanitized error envelope (`docs/api-v1.md`). */
interface BackendErrorEnvelope {
  code?: unknown;
  message?: unknown;
  details?: unknown;
}

function isBackendErrorEnvelope(value: unknown): value is BackendErrorEnvelope {
  return typeof value === "object" && value !== null;
}

function mergeAbortSignals(a: AbortSignal, b: AbortSignal | undefined): AbortSignal {
  if (b === undefined) {
    return a;
  }
  // AbortSignal.any is available in the DOM lib targeted by
  // tsconfig.app.json (ES2022 + DOM) -- no polyfill needed.
  return AbortSignal.any([a, b]);
}

/**
 * Issues one HTTP request against the configured API base URL and parses
 * the JSON response body as `T`. Throws a typed `ApiError` on any non-2xx
 * status, network failure, or timeout. Never retries automatically.
 */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = new URL(path, API_BASE_URL);
  const timeoutController = new AbortController();
  const timeoutId = setTimeout(() => timeoutController.abort(), DEFAULT_TIMEOUT_MS);
  const signal = mergeAbortSignals(timeoutController.signal, init?.signal ?? undefined);

  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: "application/json",
        ...init?.headers,
      },
      credentials: "omit",
      signal,
    });
  } catch (error: unknown) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError({ status: null, code: null, message: GENERIC_TIMEOUT_ERROR_MESSAGE });
    }
    throw new ApiError({ status: null, code: null, message: GENERIC_NETWORK_ERROR_MESSAGE });
  } finally {
    clearTimeout(timeoutId);
  }

  let parsedBody: unknown;
  try {
    parsedBody = await response.json();
  } catch {
    parsedBody = null;
  }

  if (!response.ok) {
    if (isBackendErrorEnvelope(parsedBody)) {
      const code = typeof parsedBody.code === "string" ? parsedBody.code : null;
      const message =
        typeof parsedBody.message === "string" && parsedBody.message.length > 0
          ? parsedBody.message
          : GENERIC_NON_JSON_ERROR_MESSAGE;
      throw new ApiError({
        status: response.status,
        code,
        message,
        details: parsedBody.details ?? null,
      });
    }
    throw new ApiError({
      status: response.status,
      code: null,
      message: GENERIC_NON_JSON_ERROR_MESSAGE,
    });
  }

  return parsedBody as T;
}
