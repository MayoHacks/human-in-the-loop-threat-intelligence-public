import { apiFetch } from "./client";
import type { Provenance } from "./assessments";

/**
 * Hand-written response type mirroring the backend's `AuditEventResponse`
 * DTO (`backend/app/api/v1/schemas/audit.py`) field-for-field -- no OpenAPI
 * codegen, no runtime schema library (ADR-0018 D18), mirroring `assessments.
 * ts`'s existing convention.
 *
 * This is a read of the append-only audit trail (ADR-0004): every event
 * here is a side effect of some other use case (ingestion, assessment
 * creation, review) recorded by `app.services`, never something this
 * dashboard (or any HTTP caller) creates directly.
 */

/** Mirrors the backend's `AuditAction` `StrEnum` values (values, not enum
 * objects) -- typed as a plain string rather than a literal union so this
 * module never has to be kept in lockstep with every backend enum member. */
export type AuditActionValue = string;

/** Mirrors `AuditEventResponse` (`GET /api/v1/assessments/{id}/audit-events`
 * row shape). `provenance` reuses the precise `Provenance` (`ProvenanceResponse`)
 * shape from `assessments.ts` -- unlike most nested review-packet DTOs,
 * this field is a real, precisely-typed `ProvenanceResponse | None`, not an
 * unstructured `dict[str, object]`. */
export interface AuditEvent {
  event_id: string;
  action: AuditActionValue;
  occurred_at: string;
  actor: string;
  actor_type: string;
  subject_type: string;
  subject_id: string;
  previous_state: string | null;
  new_state: string | null;
  reason: string | null;
  ruleset_version: string | null;
  details: Record<string, string>;
  is_synthetic: boolean;
  provenance: Provenance | null;
}

/**
 * Issues exactly one `GET /api/v1/assessments/{id}/audit-events` request.
 *
 * Ordering: ascending by `(occurred_at, event_id)` -- confirmed from
 * `AuditRepository`'s documented contract
 * (`backend/app/repositories/interfaces.py`) and both adapters'
 * implementations (`backend/app/adapters/memory.py`,
 * `backend/app/adapters/postgres/repositories.py`), which
 * `GetAssessmentAuditHistory`/this route return unmodified.
 *
 * Note: like `listAssessmentReviews` in `assessments.ts`, this route returns
 * `[]` even for a nonexistent `assessment_id` -- it does NOT 404. Confirmed
 * from `AuditRepository.list_for_subject`'s own contract ("a `subject_id`
 * with no matching events returns an empty list ... this is a query by
 * foreign key, not a lookup by primary identifier, so it never raises
 * `RecordNotFoundError`") and from `backend/app/api/v1/routes/audit.py`,
 * which performs no separate existence check before calling the service.
 * Callers must confirm the assessment itself exists (e.g. via
 * `getAssessment`) before treating an empty result here as meaningful.
 */
export function listAuditEvents(
  assessmentId: string,
  signal?: AbortSignal,
): Promise<AuditEvent[]> {
  return apiFetch<AuditEvent[]>(
    `/api/v1/assessments/${encodeURIComponent(assessmentId)}/audit-events`,
    { method: "GET", signal },
  );
}
