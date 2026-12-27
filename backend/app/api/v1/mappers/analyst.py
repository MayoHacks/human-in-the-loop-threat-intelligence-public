"""Mappers from stored Phase 6 analyst domain aggregates to their response
DTOs (ADR-0014, Task 6E).

Every mapper here deliberately omits ``diagnostic_excerpt``/``failure_detail``
-- see ``app.api.v1.schemas.analyst``'s module docstring.
"""

from app.api.v1.schemas.analyst import (
    AnalystNarrativeSegmentResponse,
    AnalystOutputResponse,
    GenerationAttemptResponse,
    VerificationCheckResultResponse,
    VerificationResultResponse,
)
from app.schemas.analyst import (
    AnalystNarrativeSegment,
    AnalystOutput,
    GenerationAttempt,
    VerificationCheckResult,
    VerificationResult,
)


def analyst_narrative_segment_to_response(
    segment: AnalystNarrativeSegment,
) -> AnalystNarrativeSegmentResponse:
    return AnalystNarrativeSegmentResponse(
        segment_id=segment.segment_id,
        sequence_index=segment.sequence_index,
        segment_kind=segment.segment_kind.value,
        text=segment.text,
        cited_citation_ids=list(segment.cited_citation_ids),
    )


def analyst_output_to_response(output: AnalystOutput) -> AnalystOutputResponse:
    return AnalystOutputResponse(
        output_id=output.output_id,
        schema_version=output.schema_version,
        human_review_packet_id=output.human_review_packet_id,
        attempt_id=output.attempt_id,
        segments=[analyst_narrative_segment_to_response(segment) for segment in output.segments],
        should_abstain=output.should_abstain,
        abstention_reason_codes=list(output.abstention_reason_codes),
        uncertainty_lower=output.uncertainty_lower,
        uncertainty_upper=output.uncertainty_upper,
        provider_id=output.provider_id,
        provider_adapter_version=output.provider_adapter_version,
        provider_model_id=output.provider_model_id,
        prompt_id=output.prompt_id,
        prompt_version=output.prompt_version,
        context_builder_version=output.context_builder_version,
        generator_id=output.generator_id,
        generator_version=output.generator_version,
        input_context_hash=output.input_context_hash,
        normalized_output_hash=output.normalized_output_hash,
        finish_reason=output.finish_reason,
        provider_request_id=output.provider_request_id,
        token_usage_prompt=output.token_usage_prompt,
        token_usage_completion=output.token_usage_completion,
        token_usage_total=output.token_usage_total,
        latency_ms=output.latency_ms,
        is_synthetic=output.is_synthetic,
        provenance=output.provenance.model_dump(mode="json"),
        created_at=output.created_at,
        disclosure=output.disclosure,
        checksum=output.checksum,
    )


def verification_check_result_to_response(
    check: VerificationCheckResult,
) -> VerificationCheckResultResponse:
    return VerificationCheckResultResponse(
        check_id=check.check_id.value,
        passed=check.passed,
        is_deterministically_checkable=check.is_deterministically_checkable,
        detail=check.detail,
    )


def verification_result_to_response(result: VerificationResult) -> VerificationResultResponse:
    return VerificationResultResponse(
        verification_id=result.verification_id,
        analyst_output_id=result.analyst_output_id,
        verifier_id=result.verifier_id,
        verifier_version=result.verifier_version,
        checks=[verification_check_result_to_response(check) for check in result.checks],
        overall_status=result.overall_status.value,
        is_synthetic=result.is_synthetic,
        provenance=result.provenance.model_dump(mode="json"),
        created_at=result.created_at,
        disclosure=result.disclosure,
        checksum=result.checksum,
    )


def generation_attempt_to_response(attempt: GenerationAttempt) -> GenerationAttemptResponse:
    return GenerationAttemptResponse(
        attempt_id=attempt.attempt_id,
        human_review_packet_id=attempt.human_review_packet_id,
        provider_id=attempt.provider_id,
        provider_adapter_version=attempt.provider_adapter_version,
        provider_model_id=attempt.provider_model_id,
        prompt_id=attempt.prompt_id,
        prompt_version=attempt.prompt_version,
        context_builder_version=attempt.context_builder_version,
        input_context_hash=attempt.input_context_hash,
        status=attempt.status.value,
        failure_category=attempt.failure_category.value if attempt.failure_category else None,
        provider_request_id=attempt.provider_request_id,
        token_usage_prompt=attempt.token_usage_prompt,
        token_usage_completion=attempt.token_usage_completion,
        latency_ms=attempt.latency_ms,
        analyst_output_id=attempt.analyst_output_id,
        verification_id=attempt.verification_id,
        is_synthetic=attempt.is_synthetic,
        provenance=attempt.provenance.model_dump(mode="json"),
        created_at=attempt.created_at,
        disclosure=attempt.disclosure,
        checksum=attempt.checksum,
    )
