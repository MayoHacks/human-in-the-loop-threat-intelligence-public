"""Unit tests for ``app.schemas.analyst`` (ADR-0014, Phase 6 Task 6A):
round-trip construction, ``extra="forbid"`` rejection, the
``GenerationAttempt``/``AnalystOutput`` cross-field validators, the
provider-neutral/persisted field-set separation, narrative-text
domain-safety validation, and fixed enum-membership counts.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.analyst import (
    AnalystContextBudget,
    AnalystGenerationRequest,
    AnalystGenerationResult,
    AnalystNarrativeSegment,
    AnalystNarrativeSegmentDraft,
    AnalystOutput,
    AnalystSegmentKind,
    AttemptStatus,
    FailureCategory,
    GenerationAttempt,
    VerificationCheckId,
    VerificationCheckResult,
    VerificationResult,
    VerificationStatus,
)
from app.schemas.provenance import Provenance

SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)


def make_provenance(**overrides: Any) -> Provenance:
    defaults: dict[str, Any] = {
        "source_system": "test-fixture",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return Provenance(**defaults)


def make_context_budget(**overrides: Any) -> AnalystContextBudget:
    defaults: dict[str, Any] = {"budget_version": "budget-v1"}
    defaults.update(overrides)
    return AnalystContextBudget(**defaults)


def make_segment_draft(**overrides: Any) -> AnalystNarrativeSegmentDraft:
    defaults: dict[str, Any] = {
        "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        "text": "The retrieved evidence set supports this synthesis at a moderate level.",
    }
    defaults.update(overrides)
    return AnalystNarrativeSegmentDraft(**defaults)


def make_generation_request(**overrides: Any) -> AnalystGenerationRequest:
    defaults: dict[str, Any] = {
        "human_review_packet_id": uuid4(),
        "rendered_prompt": "Fixture rendered prompt.",
        "available_citation_ids": (uuid4(),),
        "prompt_id": "analyst-v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "input_context_hash": "deadbeef",
        "context_budget": make_context_budget(),
    }
    defaults.update(overrides)
    return AnalystGenerationRequest(**defaults)


def make_generation_result(**overrides: Any) -> AnalystGenerationResult:
    defaults: dict[str, Any] = {
        "provider_id": "deterministic",
        "provider_adapter_version": "1.0",
        "provider_model_id": "deterministic-template-v1",
        "segments": (make_segment_draft(),),
    }
    defaults.update(overrides)
    return AnalystGenerationResult(**defaults)


def make_segment(**overrides: Any) -> AnalystNarrativeSegment:
    defaults: dict[str, Any] = {
        "segment_id": uuid4(),
        "sequence_index": 0,
        "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        "text": "The retrieved evidence set supports this synthesis at a moderate level.",
    }
    defaults.update(overrides)
    return AnalystNarrativeSegment(**defaults)


def make_analyst_output(**overrides: Any) -> AnalystOutput:
    defaults: dict[str, Any] = {
        "output_id": uuid4(),
        "schema_version": "1.0",
        "human_review_packet_id": uuid4(),
        "attempt_id": uuid4(),
        "segments": (make_segment(),),
        "should_abstain": False,
        "abstention_reason_codes": (),
        "provider_id": "deterministic",
        "provider_adapter_version": "1.0",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst-v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "generator_version": "1.0",
        "input_context_hash": "deadbeef",
        "normalized_output_hash": "cafebabe",
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
        "disclosure": "disclosure text",
        "checksum": "checksum-value",
    }
    defaults.update(overrides)
    return AnalystOutput(**defaults)


def make_generation_attempt(**overrides: Any) -> GenerationAttempt:
    defaults: dict[str, Any] = {
        "attempt_id": uuid4(),
        "human_review_packet_id": uuid4(),
        "provider_id": "deterministic",
        "provider_adapter_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "input_context_hash": "deadbeef",
        "status": AttemptStatus.SUCCEEDED,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
        "disclosure": "disclosure text",
        "checksum": "checksum-value",
    }
    defaults.update(overrides)
    return GenerationAttempt(**defaults)


def make_verification_check_result(**overrides: Any) -> VerificationCheckResult:
    defaults: dict[str, Any] = {
        "check_id": VerificationCheckId.CITATION_EXISTENCE,
        "passed": True,
        "is_deterministically_checkable": True,
        "detail": "All cited citation_ids resolved successfully.",
    }
    defaults.update(overrides)
    return VerificationCheckResult(**defaults)


def make_verification_result(**overrides: Any) -> VerificationResult:
    defaults: dict[str, Any] = {
        "verification_id": uuid4(),
        "analyst_output_id": uuid4(),
        "verifier_version": "1.0",
        "checks": (make_verification_check_result(),),
        "overall_status": VerificationStatus.PASSED,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
        "disclosure": "disclosure text",
        "checksum": "checksum-value",
    }
    defaults.update(overrides)
    return VerificationResult(**defaults)


_ALL_FACTORIES = [
    make_context_budget,
    make_segment_draft,
    make_generation_request,
    make_generation_result,
    make_segment,
    make_analyst_output,
    make_generation_attempt,
    make_verification_check_result,
    make_verification_result,
]


# --- round-trip construction + extra="forbid" rejection ---


@pytest.mark.parametrize("factory", _ALL_FACTORIES)
def test_constructs_with_valid_fields(factory: Any) -> None:
    instance = factory()
    assert instance is not None


@pytest.mark.parametrize("factory", _ALL_FACTORIES)
def test_rejects_unknown_field(factory: Any) -> None:
    with pytest.raises(ValidationError):
        factory(unexpected_field="nope")


@pytest.mark.parametrize("factory", _ALL_FACTORIES)
def test_is_frozen(factory: Any) -> None:
    instance = factory()
    field_name = next(iter(type(instance).model_fields))
    with pytest.raises(ValidationError):
        setattr(instance, field_name, getattr(instance, field_name))


# --- GenerationAttempt._check_failure_category_required_iff_failed ---


def test_generation_attempt_requires_failure_category_when_failed() -> None:
    with pytest.raises(ValidationError, match="failure_category is required"):
        make_generation_attempt(status=AttemptStatus.FAILED, failure_category=None)


def test_generation_attempt_accepts_failure_category_when_failed() -> None:
    attempt = make_generation_attempt(
        status=AttemptStatus.FAILED, failure_category=FailureCategory.PROVIDER_TIMEOUT
    )
    assert attempt.failure_category == FailureCategory.PROVIDER_TIMEOUT


def test_generation_attempt_rejects_failure_category_when_succeeded() -> None:
    with pytest.raises(ValidationError, match="must be None when status == SUCCEEDED"):
        make_generation_attempt(
            status=AttemptStatus.SUCCEEDED, failure_category=FailureCategory.PROVIDER_TIMEOUT
        )


def test_generation_attempt_accepts_no_failure_category_when_succeeded() -> None:
    attempt = make_generation_attempt(status=AttemptStatus.SUCCEEDED, failure_category=None)
    assert attempt.failure_category is None


# --- AnalystOutput._check_uncertainty_band_ordered ---


def test_analyst_output_rejects_inverted_uncertainty_band() -> None:
    with pytest.raises(ValidationError, match="must not exceed"):
        make_analyst_output(uncertainty_lower=0.9, uncertainty_upper=0.1)


def test_analyst_output_accepts_ordered_uncertainty_band() -> None:
    output = make_analyst_output(uncertainty_lower=0.1, uncertainty_upper=0.9)
    assert output.uncertainty_lower == 0.1
    assert output.uncertainty_upper == 0.9


def test_analyst_output_accepts_none_uncertainty_band() -> None:
    output = make_analyst_output(uncertainty_lower=None, uncertainty_upper=None)
    assert output.uncertainty_lower is None


# --- provider-neutral / persisted field-set separation ---

_FORBIDDEN_PERSISTED_FIELDS = {
    "output_id",
    "segment_id",
    "attempt_id",
    "created_at",
    "schema_version",
    "should_abstain",
    "abstention_reason_codes",
    "uncertainty_lower",
    "uncertainty_upper",
}


@pytest.mark.parametrize(
    "cls",
    [AnalystGenerationRequest, AnalystGenerationResult, AnalystNarrativeSegmentDraft],
)
def test_provider_neutral_types_carry_no_persisted_identity_fields(cls: Any) -> None:
    field_names = set(cls.model_fields.keys())
    assert field_names.isdisjoint(_FORBIDDEN_PERSISTED_FIELDS)


# --- narrative-text domain-safety validation ---


def test_segment_draft_text_rejects_operational_language() -> None:
    with pytest.raises(ValidationError):
        make_segment_draft(text="This narrative describes an attack plan against the facility.")


def test_segment_draft_text_rejects_real_data_indicator() -> None:
    with pytest.raises(ValidationError):
        make_segment_draft(text="Contact analyst at test@example.com for more.")


def test_segment_text_rejects_operational_language() -> None:
    with pytest.raises(ValidationError):
        make_segment(text="This narrative describes an attack plan against the facility.")


def test_segment_text_rejects_real_data_indicator() -> None:
    with pytest.raises(ValidationError):
        make_segment(text="Contact analyst at test@example.com for more.")


# --- fixed enum-membership counts ---


def test_verification_check_id_has_exactly_19_members() -> None:
    assert len(VerificationCheckId) == 19


def test_failure_category_has_exactly_7_members() -> None:
    assert len(FailureCategory) == 7


def test_failure_category_does_not_contain_verification_failed() -> None:
    assert "verification_failed" not in {member.value for member in FailureCategory}
