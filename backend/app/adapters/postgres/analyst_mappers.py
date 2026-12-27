"""Pure domain-model <-> row conversions for the five Phase 6 Task 6D tables
(ADR-0014 D11): ``generation_attempts``, ``analyst_outputs``,
``analyst_narrative_segments``, ``verification_results``,
``verification_checks``.

Sibling to ``app.adapters.postgres.retrieval_mappers``/``.evaluation_mappers``/
``.training_mappers``, not a modification of any of them: same style, same
rules, applied to ``app.db.analyst_models``'s five tables instead. No I/O
here -- every function is a plain, synchronous transformation.
``*_to_row`` builds the ``dict[str, Any]`` passed to ``sqlalchemy.insert(...)
.values(**row)``/``.values([...])``; ``row_to_*`` rebuilds the frozen
Pydantic domain type from a ``sqlalchemy.RowMapping``.

**Checksum ownership split (see this task's own delegation prompt and
``app.schemas.analyst``'s module docstring):**

- ``recompute_generation_attempt_checksum``/``recompute_analyst_output_checksum``
  are defined here, for the first time -- Task 6A's schema docstring
  explicitly deferred this computation to "a later persistence-layer mapper
  module," which is this one. Both follow the exact canonical-JSON
  (``sort_keys=False, separators=(",", ":")``) sha256 pattern every prior
  Phase 5A aggregate's checksum function uses (see
  ``app.adapters.postgres.retrieval_mappers.recompute_human_review_packet_checksum``
  for the closest precedent): a fixed, ordered canonical ``dict`` of every
  field except ``created_at``/``disclosure``/``checksum`` themselves (the
  same exclusion precedent as every prior aggregate), enums via ``.value``,
  ``provenance.model_dump(mode="json")``, and (for ``AnalystOutput``) nested
  ``segments`` included in persisted ``sequence_index`` order.
- ``VerificationResult.checksum`` is **not** computed here -- Task 6C's
  ``app.analyst.verifier.compute_verification_checksum`` (renamed from a
  private helper specifically so this module can import and reuse it) is
  the sole owner of that algorithm. This module imports and calls it with
  the same keyword arguments ``verify()`` already uses, never
  reimplementing it.

**Write-side verification is a repository-layer responsibility, not a
mapper-layer one** (see ``app.adapters.postgres.analyst_repositories``),
mirroring ``app.adapters.postgres.retrieval_mappers``'s identical
write/load asymmetry: ``*_to_row`` functions below do NOT independently
verify a checksum on write -- the repository recomputes and compares
*before* calling any ``*_to_row``/``insert(...)`` at all, so a mismatch
never reaches the database. ``row_to_analyst_output``/``row_to_generation_attempt``/
``row_to_verification_result``, by contrast, DO perform load-side
verification themselves (recomputing the checksum over the loaded row plus
its child family and comparing it to the row's stored ``checksum``, raising
``ChecksumIntegrityError`` on mismatch) -- a single loaded aggregate is
never part of a multi-row atomic write decision the way a batch write is.

``_check_row_floats_finite`` mirrors
``app.adapters.postgres.retrieval_mappers._check_row_floats_finite``
exactly, applied to ``analyst_outputs.uncertainty_lower``/
``.uncertainty_upper`` on load, before checksum recomputation -- the same
non-finite-value load-boundary guard ``ExplanationPacket`` already
establishes, reusing ``ChecksumIntegrityError``'s "corrupted persisted
state" semantics rather than a new class.
"""

import hashlib
import json
import math
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import RowMapping

from app.analyst.verifier import compute_verification_checksum
from app.repositories.errors import ChecksumIntegrityError
from app.schemas.analyst import (
    AnalystNarrativeSegment,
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

_ANALYST_OUTPUT_FLOAT_FIELDS = ("uncertainty_lower", "uncertainty_upper")


def _check_row_floats_finite(row: RowMapping, fields: tuple[str, ...], *, label: str) -> None:
    """Non-finite-value load-boundary guard, mirroring
    ``app.adapters.postgres.retrieval_mappers._check_row_floats_finite``
    exactly -- see module docstring."""
    for field in fields:
        value = row[field]
        if value is not None and (math.isnan(value) or math.isinf(value)):
            raise ChecksumIntegrityError(
                f"{label} carries a non-finite value in column {field!r} ({value!r}) -- "
                "corrupted persisted state, rejected before checksum recomputation."
            )


# --- generation_attempts -----------------------------------------------


def recompute_generation_attempt_checksum(attempt: GenerationAttempt) -> str:
    """Sha256 hex digest over ``attempt``'s canonical JSON representation --
    the one place this checksum algorithm is defined (Task 6D owns this;
    see module docstring). Excludes ``created_at``/``disclosure``/
    ``checksum`` themselves, mirroring every prior Phase 5A aggregate's
    identical exclusion."""
    canonical: dict[str, Any] = {
        "attempt_id": str(attempt.attempt_id),
        "human_review_packet_id": str(attempt.human_review_packet_id),
        "provider_id": attempt.provider_id,
        "provider_adapter_version": attempt.provider_adapter_version,
        "provider_model_id": attempt.provider_model_id,
        "prompt_id": attempt.prompt_id,
        "prompt_version": attempt.prompt_version,
        "context_builder_version": attempt.context_builder_version,
        "input_context_hash": attempt.input_context_hash,
        "status": attempt.status.value,
        "failure_category": (
            attempt.failure_category.value if attempt.failure_category is not None else None
        ),
        "failure_detail": attempt.failure_detail,
        "provider_request_id": attempt.provider_request_id,
        "token_usage_prompt": attempt.token_usage_prompt,
        "token_usage_completion": attempt.token_usage_completion,
        "latency_ms": attempt.latency_ms,
        "analyst_output_id": (
            str(attempt.analyst_output_id) if attempt.analyst_output_id is not None else None
        ),
        "verification_id": (
            str(attempt.verification_id) if attempt.verification_id is not None else None
        ),
        "is_synthetic": attempt.is_synthetic,
        "provenance": attempt.provenance.model_dump(mode="json"),
    }
    serialized = json.dumps(canonical, sort_keys=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def generation_attempt_to_row(attempt: GenerationAttempt) -> dict[str, Any]:
    return {
        "attempt_id": attempt.attempt_id,
        "human_review_packet_id": attempt.human_review_packet_id,
        "provider_id": attempt.provider_id,
        "provider_adapter_version": attempt.provider_adapter_version,
        "provider_model_id": attempt.provider_model_id,
        "prompt_id": attempt.prompt_id,
        "prompt_version": attempt.prompt_version,
        "context_builder_version": attempt.context_builder_version,
        "input_context_hash": attempt.input_context_hash,
        "status": attempt.status.value,
        "failure_category": (
            attempt.failure_category.value if attempt.failure_category is not None else None
        ),
        "failure_detail": attempt.failure_detail,
        "provider_request_id": attempt.provider_request_id,
        "token_usage_prompt": attempt.token_usage_prompt,
        "token_usage_completion": attempt.token_usage_completion,
        "latency_ms": attempt.latency_ms,
        "analyst_output_id": attempt.analyst_output_id,
        "verification_id": attempt.verification_id,
        "is_synthetic": attempt.is_synthetic,
        "provenance": attempt.provenance.model_dump(mode="json"),
        "created_at": attempt.created_at,
        "disclosure": attempt.disclosure,
        "checksum": attempt.checksum,
    }


def row_to_generation_attempt(row: RowMapping) -> GenerationAttempt:
    """Rebuilds a ``GenerationAttempt`` from a persisted row, verifying the
    canonical checksum before returning -- raises ``ChecksumIntegrityError``
    on mismatch; a partially trusted ``GenerationAttempt`` is never
    returned."""
    attempt = GenerationAttempt(
        attempt_id=row["attempt_id"],
        human_review_packet_id=row["human_review_packet_id"],
        provider_id=row["provider_id"],
        provider_adapter_version=row["provider_adapter_version"],
        provider_model_id=row["provider_model_id"],
        prompt_id=row["prompt_id"],
        prompt_version=row["prompt_version"],
        context_builder_version=row["context_builder_version"],
        input_context_hash=row["input_context_hash"],
        status=AttemptStatus(row["status"]),
        failure_category=(
            FailureCategory(row["failure_category"])
            if row["failure_category"] is not None
            else None
        ),
        failure_detail=row["failure_detail"],
        provider_request_id=row["provider_request_id"],
        token_usage_prompt=row["token_usage_prompt"],
        token_usage_completion=row["token_usage_completion"],
        latency_ms=row["latency_ms"],
        analyst_output_id=row["analyst_output_id"],
        verification_id=row["verification_id"],
        is_synthetic=row["is_synthetic"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
        disclosure=row["disclosure"],
        checksum=row["checksum"],
    )
    recomputed = recompute_generation_attempt_checksum(attempt)
    if recomputed != attempt.checksum:
        raise ChecksumIntegrityError(
            f"GenerationAttempt {row['attempt_id']} stored checksum {attempt.checksum!r} does "
            f"not match recomputed checksum {recomputed!r}."
        )
    return attempt


# --- analyst_outputs / analyst_narrative_segments -----------------------


def recompute_analyst_output_checksum(output: AnalystOutput) -> str:
    """Sha256 hex digest over ``output``'s canonical JSON representation
    plus its ``segments``, in ``sequence_index`` order -- the one place this
    checksum algorithm is defined (Task 6D owns this; see module
    docstring). Excludes ``created_at``/``disclosure``/``checksum``
    themselves."""
    sorted_segments = sorted(output.segments, key=lambda segment: segment.sequence_index)
    canonical: dict[str, Any] = {
        "output_id": str(output.output_id),
        "schema_version": output.schema_version,
        "human_review_packet_id": str(output.human_review_packet_id),
        "attempt_id": str(output.attempt_id),
        "segments": [
            {
                "segment_id": str(segment.segment_id),
                "sequence_index": segment.sequence_index,
                "segment_kind": segment.segment_kind.value,
                "text": segment.text,
                "cited_citation_ids": [str(cid) for cid in segment.cited_citation_ids],
            }
            for segment in sorted_segments
        ],
        "should_abstain": output.should_abstain,
        "abstention_reason_codes": list(output.abstention_reason_codes),
        "uncertainty_lower": output.uncertainty_lower,
        "uncertainty_upper": output.uncertainty_upper,
        "provider_id": output.provider_id,
        "provider_adapter_version": output.provider_adapter_version,
        "provider_model_id": output.provider_model_id,
        "prompt_id": output.prompt_id,
        "prompt_version": output.prompt_version,
        "context_builder_version": output.context_builder_version,
        "generator_id": output.generator_id,
        "generator_version": output.generator_version,
        "input_context_hash": output.input_context_hash,
        "normalized_output_hash": output.normalized_output_hash,
        "finish_reason": output.finish_reason,
        "provider_request_id": output.provider_request_id,
        "token_usage_prompt": output.token_usage_prompt,
        "token_usage_completion": output.token_usage_completion,
        "token_usage_total": output.token_usage_total,
        "latency_ms": output.latency_ms,
        "diagnostic_excerpt": output.diagnostic_excerpt,
        "is_synthetic": output.is_synthetic,
        "provenance": output.provenance.model_dump(mode="json"),
    }
    serialized = json.dumps(canonical, sort_keys=False, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def analyst_output_to_row(output: AnalystOutput) -> dict[str, Any]:
    return {
        "output_id": output.output_id,
        "schema_version": output.schema_version,
        "human_review_packet_id": output.human_review_packet_id,
        "attempt_id": output.attempt_id,
        "should_abstain": output.should_abstain,
        "abstention_reason_codes": list(output.abstention_reason_codes),
        "uncertainty_lower": output.uncertainty_lower,
        "uncertainty_upper": output.uncertainty_upper,
        "provider_id": output.provider_id,
        "provider_adapter_version": output.provider_adapter_version,
        "provider_model_id": output.provider_model_id,
        "prompt_id": output.prompt_id,
        "prompt_version": output.prompt_version,
        "context_builder_version": output.context_builder_version,
        "generator_id": output.generator_id,
        "generator_version": output.generator_version,
        "input_context_hash": output.input_context_hash,
        "normalized_output_hash": output.normalized_output_hash,
        "finish_reason": output.finish_reason,
        "provider_request_id": output.provider_request_id,
        "token_usage_prompt": output.token_usage_prompt,
        "token_usage_completion": output.token_usage_completion,
        "token_usage_total": output.token_usage_total,
        "latency_ms": output.latency_ms,
        "diagnostic_excerpt": output.diagnostic_excerpt,
        "is_synthetic": output.is_synthetic,
        "provenance": output.provenance.model_dump(mode="json"),
        "created_at": output.created_at,
        "disclosure": output.disclosure,
        "checksum": output.checksum,
    }


def analyst_narrative_segment_to_row(
    segment: AnalystNarrativeSegment, *, output_id: UUID
) -> dict[str, Any]:
    return {
        "segment_id": segment.segment_id,
        "output_id": output_id,
        "sequence_index": segment.sequence_index,
        "segment_kind": segment.segment_kind.value,
        "text": segment.text,
        "cited_citation_ids": [str(cid) for cid in segment.cited_citation_ids],
    }


def row_to_analyst_narrative_segment(row: RowMapping) -> AnalystNarrativeSegment:
    return AnalystNarrativeSegment(
        segment_id=row["segment_id"],
        sequence_index=row["sequence_index"],
        segment_kind=AnalystSegmentKind(row["segment_kind"]),
        text=row["text"],
        cited_citation_ids=tuple(UUID(cid) for cid in row["cited_citation_ids"]),
    )


def row_to_analyst_output(
    row: RowMapping, segments: list[AnalystNarrativeSegment]
) -> AnalystOutput:
    """Rebuilds an ``AnalystOutput`` from a persisted row plus its
    persisted-order ``segments`` -- verifying the non-finite-value
    load-boundary guard and the canonical checksum before returning. Raises
    ``ChecksumIntegrityError`` on either a non-finite loaded value or a
    checksum mismatch; a partially trusted ``AnalystOutput`` is never
    returned."""
    _check_row_floats_finite(row, _ANALYST_OUTPUT_FLOAT_FIELDS, label="AnalystOutput")

    output = AnalystOutput(
        output_id=row["output_id"],
        schema_version=row["schema_version"],
        human_review_packet_id=row["human_review_packet_id"],
        attempt_id=row["attempt_id"],
        segments=tuple(segments),
        should_abstain=row["should_abstain"],
        abstention_reason_codes=tuple(row["abstention_reason_codes"]),
        uncertainty_lower=row["uncertainty_lower"],
        uncertainty_upper=row["uncertainty_upper"],
        provider_id=row["provider_id"],
        provider_adapter_version=row["provider_adapter_version"],
        provider_model_id=row["provider_model_id"],
        prompt_id=row["prompt_id"],
        prompt_version=row["prompt_version"],
        context_builder_version=row["context_builder_version"],
        generator_id=row["generator_id"],
        generator_version=row["generator_version"],
        input_context_hash=row["input_context_hash"],
        normalized_output_hash=row["normalized_output_hash"],
        finish_reason=row["finish_reason"],
        provider_request_id=row["provider_request_id"],
        token_usage_prompt=row["token_usage_prompt"],
        token_usage_completion=row["token_usage_completion"],
        token_usage_total=row["token_usage_total"],
        latency_ms=row["latency_ms"],
        diagnostic_excerpt=row["diagnostic_excerpt"],
        is_synthetic=row["is_synthetic"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
        disclosure=row["disclosure"],
        checksum=row["checksum"],
    )
    recomputed = recompute_analyst_output_checksum(output)
    if recomputed != output.checksum:
        raise ChecksumIntegrityError(
            f"AnalystOutput {row['output_id']} stored checksum {output.checksum!r} does not "
            f"match recomputed checksum {recomputed!r}."
        )
    return output


# --- verification_results / verification_checks -------------------------


def verification_check_result_to_row(
    check: VerificationCheckResult, *, verification_id: UUID, sequence_index: int
) -> dict[str, Any]:
    """Builds one ``verification_checks`` row. ``verification_check_id`` is
    this table's own synthetic primary key -- ``VerificationCheckResult``
    carries no such id itself -- a fresh one is minted here, at write time,
    for every row, mirroring
    ``app.adapters.postgres.retrieval_mappers.ranked_evidence_item_to_row``'s
    identical ``uuid4()``-at-write-time precedent."""
    return {
        "verification_check_id": uuid4(),
        "verification_id": verification_id,
        "sequence_index": sequence_index,
        "check_id": check.check_id.value,
        "passed": check.passed,
        "is_deterministically_checkable": check.is_deterministically_checkable,
        "detail": check.detail,
    }


def row_to_verification_check_result(row: RowMapping) -> VerificationCheckResult:
    return VerificationCheckResult(
        check_id=VerificationCheckId(row["check_id"]),
        passed=row["passed"],
        is_deterministically_checkable=row["is_deterministically_checkable"],
        detail=row["detail"],
    )


def verification_result_to_row(result: VerificationResult) -> dict[str, Any]:
    return {
        "verification_id": result.verification_id,
        "analyst_output_id": result.analyst_output_id,
        "verifier_id": result.verifier_id,
        "verifier_version": result.verifier_version,
        "overall_status": result.overall_status.value,
        "is_synthetic": result.is_synthetic,
        "provenance": result.provenance.model_dump(mode="json"),
        "created_at": result.created_at,
        "disclosure": result.disclosure,
        "checksum": result.checksum,
    }


def row_to_verification_result(
    row: RowMapping, checks: list[VerificationCheckResult]
) -> VerificationResult:
    """Rebuilds a ``VerificationResult`` from a persisted row plus its
    persisted-order ``checks`` -- verifying the canonical checksum (via
    ``app.analyst.verifier.compute_verification_checksum``, Task 6C's own
    algorithm, reused not reimplemented -- see module docstring) before
    returning. Raises ``ChecksumIntegrityError`` on mismatch; a partially
    trusted ``VerificationResult`` is never returned."""
    result = VerificationResult(
        verification_id=row["verification_id"],
        analyst_output_id=row["analyst_output_id"],
        verifier_id=row["verifier_id"],
        verifier_version=row["verifier_version"],
        checks=tuple(checks),
        overall_status=VerificationStatus(row["overall_status"]),
        is_synthetic=row["is_synthetic"],
        provenance=Provenance.model_validate(row["provenance"]),
        created_at=row["created_at"],
        disclosure=row["disclosure"],
        checksum=row["checksum"],
    )
    recomputed = compute_verification_checksum(
        verification_id=result.verification_id,
        analyst_output_id=result.analyst_output_id,
        verifier_version=result.verifier_version,
        checks=result.checks,
        overall_status=result.overall_status,
    )
    if recomputed != result.checksum:
        raise ChecksumIntegrityError(
            f"VerificationResult {row['verification_id']} stored checksum "
            f"{result.checksum!r} does not match recomputed checksum {recomputed!r}."
        )
    return result
