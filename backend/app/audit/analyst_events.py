"""Named audit-event wrappers for Phase 6 analyst-generation/verification
events (ADR-0014 D12, Task 6E).

Mirrors ``app.audit.service``'s existing named-wrapper convention exactly
(``assessment_created_event``/``submitted_for_review_event``/etc.): every
function here routes through ``app.audit.service.record_event``, the single
construction path for every ``AuditEvent`` in this codebase -- never
constructs ``AuditEvent`` directly.

Every attempt (succeeded or failed) and every verification (any
``overall_status``) is audited with no exception (ADR-0014 D12). Audit
payloads (``details``) carry only identifiers and bounded metadata --
provider id, provider/adapter version, prompt id/version, ``overall_status``,
``failure_category`` where applicable, token usage, latency -- **never**
narrative text, and **never** ``diagnostic_excerpt``/``failure_detail``
(which live once in ``analyst_outputs``/``generation_attempts``, referenced
by id only). Every event's ``occurred_at`` is the audited record's own
``created_at`` -- the same ``Clock`` read ``AnalystAgent.generate()`` already
performed once for that record, never a fresh wall-clock read here.
"""

from uuid import UUID

from app.audit.service import record_event
from app.schemas.analyst import GenerationAttempt, VerificationResult
from app.schemas.audit import AuditEvent
from app.schemas.enums import AuditAction
from app.schemas.provenance import Provenance

_ANALYST_AGENT_ACTOR_TYPE = "analyst_agent"
_GROUNDING_VERIFIER_ACTOR_TYPE = "grounding_verifier"


def _token_usage_field(value: int | None) -> str:
    return "" if value is None else str(value)


def analyst_generation_attempt_succeeded_event(
    *, attempt: GenerationAttempt, actor: str, provenance: Provenance
) -> AuditEvent:
    """One event per successful ``GenerationAttempt`` (ADR-0014 D7 lifecycle
    table's "attempt + verification" audit-event column, attempt half).
    ``attempt.status`` must already be ``SUCCEEDED``."""
    return record_event(
        action=AuditAction.ANALYST_GENERATION_ATTEMPT_SUCCEEDED,
        subject_type="GenerationAttempt",
        subject_id=attempt.attempt_id,
        actor=actor,
        actor_type=_ANALYST_AGENT_ACTOR_TYPE,
        occurred_at=attempt.created_at,
        new_state="succeeded",
        reason=(
            f"Analyst generation attempt {attempt.attempt_id} succeeded for "
            f"human review packet {attempt.human_review_packet_id}."
        ),
        provenance=provenance,
        details={
            "human_review_packet_id": str(attempt.human_review_packet_id),
            "provider_id": attempt.provider_id,
            "provider_adapter_version": attempt.provider_adapter_version,
            "provider_model_id": attempt.provider_model_id or "",
            "prompt_id": attempt.prompt_id or "",
            "prompt_version": attempt.prompt_version or "",
            "token_usage_prompt": _token_usage_field(attempt.token_usage_prompt),
            "token_usage_completion": _token_usage_field(attempt.token_usage_completion),
            "latency_ms": _token_usage_field(attempt.latency_ms),
            "analyst_output_id": (
                str(attempt.analyst_output_id) if attempt.analyst_output_id is not None else ""
            ),
            "verification_id": (
                str(attempt.verification_id) if attempt.verification_id is not None else ""
            ),
        },
    )


def analyst_generation_attempt_failed_event(
    *, attempt: GenerationAttempt, actor: str, provenance: Provenance
) -> AuditEvent:
    """One event per failed ``GenerationAttempt`` -- every attempt failure
    is audited with its ``failure_category`` (ADR-0014 D12), never with
    ``failure_detail`` (bounded, first-party diagnostic text that lives only
    on the persisted ``GenerationAttempt`` row, referenced by id). Raises
    ``AssertionError`` if ``attempt.failure_category`` is ``None`` -- the
    schema's own ``model_validator`` already guarantees this cannot happen
    for a genuinely ``FAILED`` attempt."""
    assert attempt.failure_category is not None
    return record_event(
        action=AuditAction.ANALYST_GENERATION_ATTEMPT_FAILED,
        subject_type="GenerationAttempt",
        subject_id=attempt.attempt_id,
        actor=actor,
        actor_type=_ANALYST_AGENT_ACTOR_TYPE,
        occurred_at=attempt.created_at,
        new_state="failed",
        reason=(
            f"Analyst generation attempt {attempt.attempt_id} failed "
            f"({attempt.failure_category.value}) for human review packet "
            f"{attempt.human_review_packet_id}."
        ),
        provenance=provenance,
        details={
            "human_review_packet_id": str(attempt.human_review_packet_id),
            "provider_id": attempt.provider_id,
            "provider_adapter_version": attempt.provider_adapter_version,
            "failure_category": attempt.failure_category.value,
        },
    )


def analyst_verification_recorded_event(
    *,
    verification: VerificationResult,
    human_review_packet_id: UUID,
    actor: str,
    provenance: Provenance,
) -> AuditEvent:
    """One event per recorded ``VerificationResult`` -- every verification
    (``PASSED``, ``PASSED_WITH_UNVERIFIED_PROPERTIES``, or ``FAILED``) is
    audited with no exception (ADR-0014 D7 lifecycle table, D12)."""
    return record_event(
        action=AuditAction.ANALYST_VERIFICATION_RECORDED,
        subject_type="VerificationResult",
        subject_id=verification.verification_id,
        actor=actor,
        actor_type=_GROUNDING_VERIFIER_ACTOR_TYPE,
        occurred_at=verification.created_at,
        new_state=verification.overall_status.value,
        reason=(
            f"Verification {verification.verification_id} recorded status "
            f"{verification.overall_status.value} for analyst output "
            f"{verification.analyst_output_id}."
        ),
        provenance=provenance,
        details={
            "human_review_packet_id": str(human_review_packet_id),
            "analyst_output_id": str(verification.analyst_output_id),
            "verifier_id": verification.verifier_id,
            "verifier_version": verification.verifier_version,
            "overall_status": verification.overall_status.value,
        },
    )
