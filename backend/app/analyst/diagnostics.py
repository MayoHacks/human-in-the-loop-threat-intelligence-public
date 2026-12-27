"""Fixed, first-party ``FailureCategory`` diagnostic-message templates
(Phase 6 Task 6A, ADR-0014).

Mirrors ``app.claims.templates``'s exact fixed-template style: every
function here builds a plain, bounded ``str`` from a fixed template with
only numeric/enum/bounded-string keyword substitution -- never a raw
exception object, never free-form caller text, never ``**kwargs``. This is
the load-bearing security property of this module: no function signature
defined here can accept arbitrary text, so no unvalidated provider
response, exception message, or other untrusted string can ever reach
``GenerationAttempt.failure_detail``/``AnalystOutput.diagnostic_excerpt``
through this module. ``AnalystDiagnosticText`` validation
(``NonActionableText`` + ``reject_real_data_indicators``) on those two
fields is defense-in-depth *on top of* this construction contract, not a
substitute for it.

This module must never import ``app.analyst.providers.*`` or ``anthropic``
-- doing so would reintroduce exactly the untrusted-text pathway this
module's narrow function signatures are designed to structurally prevent.
No such import exists anywhere in this file.

Pure, no-I/O: imports nothing from ``app.repositories``/``app.services``.
"""

from collections.abc import Callable

from app.schemas.analyst import AnalystDiagnosticText, FailureCategory


def credential_missing_message() -> str:
    return "ANTHROPIC_API_KEY is required when ANALYST_PROVIDER=anthropic and no value was set."


def model_id_missing_message() -> str:
    return "ANALYST_MODEL_ID is required when ANALYST_PROVIDER=anthropic and no value was set."


def context_budget_exceeded_message(*, max_claims: int, max_segments: int) -> str:
    return (
        f"minimum required context did not fit within the configured budget "
        f"(max_claims={max_claims}, max_segments={max_segments})."
    )


def provider_timeout_message(*, elapsed_ms: int) -> str:
    return f"provider call timed out after {elapsed_ms}ms."


def provider_rate_limited_message() -> str:
    return "provider reported rate limiting for this request."


def provider_response_invalid_message() -> str:
    return "provider response could not be normalized into the expected structured output."


def unknown_provider_error_message() -> str:
    return "an unclassified provider error occurred."


_MESSAGE_BUILDERS: dict[FailureCategory, Callable[..., str]] = {
    FailureCategory.CREDENTIAL_MISSING: credential_missing_message,
    FailureCategory.MODEL_ID_MISSING: model_id_missing_message,
    FailureCategory.CONTEXT_BUDGET_EXCEEDED: context_budget_exceeded_message,
    FailureCategory.PROVIDER_TIMEOUT: provider_timeout_message,
    FailureCategory.PROVIDER_RATE_LIMITED: provider_rate_limited_message,
    FailureCategory.PROVIDER_RESPONSE_INVALID: provider_response_invalid_message,
    FailureCategory.UNKNOWN_PROVIDER_ERROR: unknown_provider_error_message,
}


def build_failure_detail(category: FailureCategory, **params: int | str) -> AnalystDiagnosticText:
    """The ONLY function in this codebase permitted to populate
    ``GenerationAttempt.failure_detail``/``AnalystOutput.diagnostic_excerpt``.

    Looks up the fixed template for ``category`` and calls it with only the
    caller-supplied keyword parameters -- never accepts a raw exception,
    raw provider text, or free-form string. Validated through
    ``AnalystDiagnosticText`` (``NonActionableText`` +
    ``reject_real_data_indicators``) as defense-in-depth on top of this
    construction contract.
    """
    builder = _MESSAGE_BUILDERS[category]
    return builder(**params)
