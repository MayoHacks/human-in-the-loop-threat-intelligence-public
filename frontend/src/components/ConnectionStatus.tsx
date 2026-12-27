import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import { getHealth, type HealthResponse } from "../api/health";
import { ErrorState } from "./ErrorState";

type ConnectionState =
  | { status: "loading" }
  | { status: "ok"; health: HealthResponse }
  | { status: "error"; error: ApiError };

/**
 * Calls `getHealth()` once on mount and renders a bounded loading / ok /
 * error state. Aborts the in-flight request on unmount so no state update
 * happens after this component is gone.
 */
export function ConnectionStatus() {
  const [state, setState] = useState<ConnectionState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();

    getHealth(controller.signal)
      .then((health) => {
        setState({ status: "ok", health });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        const apiError =
          error instanceof ApiError
            ? error
            : new ApiError({ status: null, code: null, message: "Unexpected client error." });
        setState({ status: "error", error: apiError });
      });

    return () => controller.abort();
  }, []);

  if (state.status === "loading") {
    return (
      <div className="connection-status">
        <span className="connection-status__badge" role="status">
          Checking API connection&hellip;
        </span>
      </div>
    );
  }

  if (state.status === "ok") {
    return (
      <div className="connection-status">
        <span
          className="connection-status__badge connection-status__badge--ok"
          role="status"
        >
          API connected ({state.health.status})
        </span>
      </div>
    );
  }

  return (
    <div className="connection-status">
      <span
        className="connection-status__badge connection-status__badge--error"
        role="status"
      >
        API unreachable
      </span>
      <ErrorState error={state.error} heading="Unable to connect to the API" />
    </div>
  );
}
