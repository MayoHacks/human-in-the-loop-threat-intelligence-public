import { apiFetch } from "./client";

/**
 * Hand-written response type mirroring the backend's `GET /health` body
 * (`{"status": "ok"}`) -- no OpenAPI codegen, no runtime schema framework
 * (ADR-0018 D18). `GET /health` is the only route outside `/api/v1`,
 * documented as having zero request-scoped dependency.
 */
export interface HealthResponse {
  status: string;
}

/** Issues exactly one `GET /health` request. The only network call this
 * task's frontend makes. */
export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/health", { method: "GET", signal });
}
