"""Phase 6 analyst API v1 DTOs (ADR-0014, Task 6E).

Read-only: no request DTO -- narrative generation is CLI-only
(``backend/scripts/generate_analyst_narrative.py``), never triggered via
HTTP (ADR-0014's API/CLI boundary). ``diagnostic_excerpt``/``failure_detail``
are **never** included on any response DTO in this module, per ADR-0014
D11's default-exclusion policy -- ``GenerationAttemptResponse`` carries
every ``GenerationAttempt`` field except ``failure_detail``.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AnalystNarrativeSegmentResponse(BaseModel):
    """Response-side mirror of one stored ``AnalystNarrativeSegment``."""

    model_config = ConfigDict(frozen=True)

    segment_id: UUID
    sequence_index: int
    segment_kind: str
    text: str
    cited_citation_ids: list[UUID]


class AnalystOutputResponse(BaseModel):
    """Response-side mirror of a stored ``AnalystOutput`` aggregate,
    including its ``segments``. Never carries ``diagnostic_excerpt`` (ADR-0014
    D11's default-exclusion policy)."""

    model_config = ConfigDict(frozen=True)

    output_id: UUID
    schema_version: str
    human_review_packet_id: UUID
    attempt_id: UUID
    segments: list[AnalystNarrativeSegmentResponse]
    should_abstain: bool
    abstention_reason_codes: list[str]
    uncertainty_lower: float | None
    uncertainty_upper: float | None
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str
    prompt_id: str
    prompt_version: str
    context_builder_version: str
    generator_id: str
    generator_version: str
    input_context_hash: str
    normalized_output_hash: str
    finish_reason: str | None
    provider_request_id: str | None
    token_usage_prompt: int | None
    token_usage_completion: int | None
    token_usage_total: int | None
    latency_ms: int | None
    is_synthetic: bool
    provenance: dict[str, object]
    created_at: datetime
    disclosure: str
    checksum: str


class VerificationCheckResultResponse(BaseModel):
    """Response-side mirror of one stored ``VerificationCheckResult``."""

    model_config = ConfigDict(frozen=True)

    check_id: str
    passed: bool
    is_deterministically_checkable: bool
    detail: str


class VerificationResultResponse(BaseModel):
    """Response-side mirror of a stored ``VerificationResult`` aggregate,
    including its ``checks``."""

    model_config = ConfigDict(frozen=True)

    verification_id: UUID
    analyst_output_id: UUID
    verifier_id: str
    verifier_version: str
    checks: list[VerificationCheckResultResponse]
    overall_status: str
    is_synthetic: bool
    provenance: dict[str, object]
    created_at: datetime
    disclosure: str
    checksum: str


class GenerationAttemptResponse(BaseModel):
    """Response-side mirror of a stored ``GenerationAttempt`` -- every field
    except ``failure_detail`` (ADR-0014 D11's default-exclusion policy;
    ``failure_category`` alone, the structured machine-readable diagnosis,
    is exposed)."""

    model_config = ConfigDict(frozen=True)

    attempt_id: UUID
    human_review_packet_id: UUID
    provider_id: str
    provider_adapter_version: str
    provider_model_id: str | None
    prompt_id: str | None
    prompt_version: str | None
    context_builder_version: str
    input_context_hash: str
    status: str
    failure_category: str | None
    provider_request_id: str | None
    token_usage_prompt: int | None
    token_usage_completion: int | None
    latency_ms: int | None
    analyst_output_id: UUID | None
    verification_id: UUID | None
    is_synthetic: bool
    provenance: dict[str, object]
    created_at: datetime
    disclosure: str
    checksum: str
