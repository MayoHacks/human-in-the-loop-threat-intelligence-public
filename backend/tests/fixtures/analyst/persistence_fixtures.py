"""Shared, fully-valid ``GenerationAttempt``/``AnalystOutput``/
``VerificationResult`` builders for Phase 6 Task 6D's persistence-layer test
suites (unit/adapters, contract, and ``tests/db``).

Sibling to ``tests.fixtures.analyst.packet_fixtures``/``.verifier_fixtures``,
built directly on top of them: ``make_generation_attempt`` mints a
fully-valid ``GenerationAttempt`` (checksum computed via
``app.adapters.postgres.analyst_mappers.recompute_generation_attempt_checksum``
so a caller never has to hand-compute or hard-code one),
``make_valid_analyst_output`` mints a fully-valid ``AnalystOutput`` (starting
from ``verifier_fixtures.make_analyst_output``'s field defaults, but with a
real, correctly recomputed ``checksum`` rather than that module's
deliberately-placeholder one -- that module's own docstring documents this
exact gotcha), and ``make_valid_verification_result`` returns a fully-valid
``VerificationResult`` by actually running ``app.analyst.verifier.verify()``
over ``verifier_fixtures.make_verify_kwargs()``'s fully-grounded baseline
scenario, so its checksum, ``checks`` tuple, and ``overall_status`` are all
genuinely self-consistent (never hand-assembled).

Every entity, id, and text value below is fully synthetic per
``docs/safety-and-scope.md``.
"""

from typing import Any

from app.adapters.postgres.analyst_mappers import (
    recompute_analyst_output_checksum,
    recompute_generation_attempt_checksum,
)
from app.analyst.verifier import verify
from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystOutput,
    AttemptStatus,
    GenerationAttempt,
    VerificationResult,
)
from tests.fixtures.analyst.packet_fixtures import (
    FIXTURE_PACKET_ID,
    FIXTURE_TIME,
    make_provenance,
)
from tests.fixtures.analyst.verifier_fixtures import (
    FIXTURE_ATTEMPT_ID,
    make_analyst_output,
    make_verify_kwargs,
)

FIXTURE_GENERATION_ATTEMPT_ID = FIXTURE_ATTEMPT_ID


def make_generation_attempt(**overrides: Any) -> GenerationAttempt:
    """A fully-valid ``GenerationAttempt`` (succeeded path by default) with
    a genuinely recomputed checksum. Pass ``status=AttemptStatus.FAILED``
    plus a ``failure_category``/(optionally) ``failure_detail`` for the
    failed-path shape; every optional field defaults to ``None`` so a
    caller can exercise every-optional-field-null coverage by simply not
    overriding anything."""
    defaults: dict[str, Any] = {
        "attempt_id": FIXTURE_GENERATION_ATTEMPT_ID,
        "human_review_packet_id": FIXTURE_PACKET_ID,
        "provider_id": "deterministic",
        "provider_adapter_version": "deterministic-provider-v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "input_context_hash": "fixture-input-context-hash",
        "status": AttemptStatus.SUCCEEDED,
        "failure_category": None,
        "failure_detail": None,
        "provider_request_id": None,
        "token_usage_prompt": None,
        "token_usage_completion": None,
        "latency_ms": None,
        "analyst_output_id": None,
        "verification_id": None,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": ANALYST_DISCLOSURE_TEXT,
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    attempt = GenerationAttempt(**defaults)
    checksum = recompute_generation_attempt_checksum(attempt)
    return attempt.model_copy(update={"checksum": checksum})


def make_valid_analyst_output(**overrides: Any) -> AnalystOutput:
    """A fully-valid ``AnalystOutput`` with a genuinely recomputed checksum
    (``verifier_fixtures.make_analyst_output``'s own ``checksum`` default is
    a deliberate placeholder -- see that module's docstring -- this wrapper
    fixes it up so Task 6D's write-time checksum verification always
    accepts the result unless a test deliberately overrides ``checksum``
    itself)."""
    if "checksum" in overrides:
        return make_analyst_output(**overrides)
    output = make_analyst_output(**overrides)
    checksum = recompute_analyst_output_checksum(output)
    return output.model_copy(update={"checksum": checksum})


def make_valid_verification_result(**overrides: Any) -> VerificationResult:
    """A fully-valid ``VerificationResult`` produced by actually running
    ``app.analyst.verifier.verify()`` over
    ``verifier_fixtures.make_verify_kwargs()``'s fully-grounded baseline --
    genuinely self-consistent ``checks``/``overall_status``/``checksum``,
    never hand-assembled. Pass ``analyst_output_id``/``verification_id`` (or
    any other ``verify()`` keyword) to target a different
    already-persisted ``AnalystOutput``."""
    kwargs = make_verify_kwargs(**overrides)
    return verify(**kwargs)
