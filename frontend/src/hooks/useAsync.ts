import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../api/client";

export type UseAsyncState<T> =
  | { status: "loading"; data: null; error: null }
  | { status: "success"; data: T; error: null }
  | { status: "error"; data: null; error: ApiError };

export interface UseAsyncResult<T> {
  status: "loading" | "success" | "error";
  data: T | null;
  error: ApiError | null;
  refetch: () => void;
}

const LOADING_STATE: UseAsyncState<never> = { status: "loading", data: null, error: null };

/**
 * Shared fetch-lifecycle hook (Task 10C), generalized from
 * `ConnectionStatus`'s own `useEffect` + `AbortController` pattern (Task
 * 10B) once real reuse existed across three call sites (queue list,
 * assessment detail, assessment reviews).
 *
 * `fetchFn` is called once per effect run with a fresh `AbortController`'s
 * signal; the in-flight request is aborted whenever `deps` changes,
 * whenever `refetch()` is called, or when the calling component unmounts.
 * A response that resolves/rejects after its own request was aborted is
 * silently ignored -- it never calls `setState`. There is no automatic
 * retry anywhere in this hook.
 */
export function useAsync<T>(
  fetchFn: (signal: AbortSignal) => Promise<T>,
  deps: React.DependencyList,
): UseAsyncResult<T> {
  const [state, setState] = useState<UseAsyncState<T>>(LOADING_STATE);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    // Resets to the loading state at the start of every new request --
    // mirrors react.dev's own documented data-fetching-in-an-effect
    // pattern (https://react.dev/learn/synchronizing-with-effects, the
    // `setBio(null)`-before-`fetchBio(...).then(...)` example), which also
    // calls `setState` synchronously here, before the async fetch begins.
    // `eslint-plugin-react-hooks`'s newer `set-state-in-effect` rule flags
    // this exact, officially-endorsed shape; this is a known heuristic
    // false positive for a genuine external-system (network) sync, not a
    // derived-state anti-pattern the rule is meant to catch.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setState(LOADING_STATE);

    fetchFn(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) {
          return;
        }
        setState({ status: "success", data, error: null });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        const apiError =
          error instanceof ApiError
            ? error
            : new ApiError({ status: null, code: null, message: "Unexpected client error." });
        setState({ status: "error", data: null, error: apiError });
      });

    return () => controller.abort();
    // Deliberately spreads the caller-supplied `deps` (plus the internal
    // refetch `version` counter) rather than a static literal array --
    // `useAsync`'s whole purpose is to let each call site supply its own
    // dependency list (e.g. a route param). ESLint's `react-hooks/
    // exhaustive-deps` cannot statically verify a spread dependency array;
    // this is a known lint-tooling limitation for a generic hook shape
    // like this one, not a bypass of the rule's actual intent.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, version]);

  const refetch = useCallback(() => {
    setVersion((current) => current + 1);
  }, []);

  return { status: state.status, data: state.data, error: state.error, refetch };
}
