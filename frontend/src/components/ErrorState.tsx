import type { ApiError } from "../api/client";

/**
 * Bounded `ApiError` display. Never surfaces a raw response body, SQL
 * text, stack trace, or other internal detail (ADR-0018 D14) -- every
 * rendered string comes from this component's own fixed copy table, never
 * from `error.message` directly. An error code this table does not
 * explicitly recognize renders the same bounded generic copy as an
 * unknown code, not the backend's own message text.
 */

const KNOWN_ERROR_COPY: Readonly<Record<string, string>> = {
  record_not_found: "The requested record was not found.",
  duplicate_identifier: "A record with that identifier already exists.",
  assessment_already_finalized: "This assessment has already been finalized.",
  non_monotonic_review_timestamp: "The review timestamp conflicts with an existing review.",
  invalid_assessment_revision: "The submitted assessment revision is invalid.",
  synthetic_data_violation: "The submitted data did not pass the synthetic-data attestation gate.",
  validation_error: "The request did not pass validation.",
  domain_error: "The request could not be completed.",
  internal_error: "The API encountered an unexpected error.",
};

const GENERIC_ERROR_COPY = "Something went wrong. Please try again.";
const NETWORK_ERROR_COPY =
  "Unable to reach the API. Check that the backend server is running and reachable.";

function resolveErrorCopy(error: ApiError): string {
  if (error.status === null) {
    // No HTTP response was ever received -- a network failure or timeout.
    return NETWORK_ERROR_COPY;
  }
  if (error.code !== null && error.code in KNOWN_ERROR_COPY) {
    return KNOWN_ERROR_COPY[error.code] ?? GENERIC_ERROR_COPY;
  }
  return GENERIC_ERROR_COPY;
}

export interface ErrorStateProps {
  error: ApiError;
  /** Optional heading override; defaults to a bounded, generic heading. */
  heading?: string;
}

export function ErrorState({ error, heading = "Something went wrong" }: ErrorStateProps) {
  return (
    <div className="error-state" role="alert">
      <p className="error-state__heading">{heading}</p>
      <p>{resolveErrorCopy(error)}</p>
    </div>
  );
}
