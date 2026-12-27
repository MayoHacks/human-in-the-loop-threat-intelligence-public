"""Hand-pinned, fully synthetic ``EvidenceBundle``/``AnalystOutput``/
``AnalystNarrativeSegment``/``AnalystContextBudget`` fixture data (Phase 6
Task 6C, ADR-0014), sibling to ``tests.fixtures.analyst.packet_fixtures`` and
built directly on top of its ``HumanReviewPacket``/``AnalysisClaim``/
``EvidenceCitation``/``ClaimEvidenceLink`` fixtures and shared UUID
constants, so a ``GroundingVerifier.verify()`` call composed from
``make_verify_kwargs()`` below is grounded end to end (packet -> claims ->
citations -> evidence bundle -> analyst output) exactly like
``tests.fixtures.analyst.packet_fixtures.build_fixture_bundle`` composes
Task 6B's own context-builder/provider fixtures.

Kept as a new sibling module rather than an extension of
``packet_fixtures.py`` (an allowed choice per this task's scope) to keep
``packet_fixtures.py`` -- already relied upon, unmodified, by
``test_context_builder.py``/``test_deterministic_provider.py`` -- entirely
untouched.

Every entity, id, and text value below is fully synthetic per
``docs/safety-and-scope.md``.
"""

from typing import Any
from uuid import UUID

from app.schemas.analyst import (
    ANALYST_DISCLOSURE_TEXT,
    AnalystContextBudget,
    AnalystNarrativeSegment,
    AnalystOutput,
    AnalystSegmentKind,
)
from app.schemas.enums import EvidentiaryStance
from app.schemas.retrieval import EvidenceBundle, RankedEvidenceItem
from tests.fixtures.analyst.packet_fixtures import (
    CHUNK_1_ID,
    CHUNK_2_ID,
    CHUNK_3_ID,
    CITATION_1_ID,
    DOCUMENT_1_ID,
    FIXTURE_DATASET_SNAPSHOT_ID,
    FIXTURE_EVIDENCE_BUNDLE_ID,
    FIXTURE_EXPLANATION_ID,
    FIXTURE_PACKET_ID,
    FIXTURE_SCENARIO_ID,
    FIXTURE_TIME,
    build_fixture_bundle,
    make_provenance,
)

# --- fixture identifiers new to this module ---

FIXTURE_OUTPUT_ID = UUID("c0000000-0000-4000-8000-000000000060")
FIXTURE_ATTEMPT_ID = UUID("c0000000-0000-4000-8000-000000000061")
FIXTURE_VERIFICATION_ID = UUID("c0000000-0000-4000-8000-000000000062")
FIXTURE_SEGMENT_1_ID = UUID("c0000000-0000-4000-8000-000000000070")
FIXTURE_SEGMENT_2_ID = UUID("c0000000-0000-4000-8000-000000000071")
FIXTURE_RETRIEVAL_CONFIGURATION_ID = UUID("c0000000-0000-4000-8000-000000000080")
FIXTURE_RETRIEVAL_RUN_ID = UUID("c0000000-0000-4000-8000-000000000081")

# A chunk id deliberately absent from make_evidence_bundle()'s default
# items -- used to construct a genuine CITATION_MEMBERSHIP negative fixture
# (a citation that exists in the packet's citation set but resolves to a
# chunk outside the packet's own evidence bundle).
CHUNK_NOT_IN_BUNDLE_ID = UUID("c0000000-0000-4000-8000-000000000090")
CITATION_NOT_IN_BUNDLE_ID = UUID("c0000000-0000-4000-8000-000000000091")

FIXTURE_VERIFIER_VERSION = "grounding-verifier-v1"

# Plain, generic narrative text carrying no capitalized entity-like
# candidate at all (every word is either lowercase or excluded
# sentence-initial capitalization) -- the deliberately "boring" default so
# ENTITY_VOCABULARY_CONSISTENCY passes trivially unless a test overrides
# segment text specifically to exercise it.
_DEFAULT_SEGMENT_TEXT = (
    "The retrieved evidence set includes citations supporting this assessment; see cited "
    "references for detail."
)


def make_context_budget(**overrides: Any) -> AnalystContextBudget:
    defaults: dict[str, Any] = {"budget_version": "budget-v1"}
    defaults.update(overrides)
    return AnalystContextBudget(**defaults)


def make_ranked_evidence_item(**overrides: Any) -> RankedEvidenceItem:
    defaults: dict[str, Any] = {
        "evidence_chunk_id": CHUNK_1_ID,
        "evidence_document_id": DOCUMENT_1_ID,
        "rank": 0,
        "score": 0.9,
        "classification": EvidentiaryStance.SUPPORTING,
    }
    defaults.update(overrides)
    return RankedEvidenceItem(**defaults)


def make_evidence_bundle(**overrides: Any) -> EvidenceBundle:
    defaults: dict[str, Any] = {
        "bundle_id": FIXTURE_EVIDENCE_BUNDLE_ID,
        "schema_version": "1.0",
        "dataset_snapshot_id": FIXTURE_DATASET_SNAPSHOT_ID,
        "scenario_id": FIXTURE_SCENARIO_ID,
        "retrieval_configuration_id": FIXTURE_RETRIEVAL_CONFIGURATION_ID,
        "retrieval_run_id": FIXTURE_RETRIEVAL_RUN_ID,
        "items": [
            make_ranked_evidence_item(evidence_chunk_id=CHUNK_1_ID, rank=0, score=0.9),
            make_ranked_evidence_item(evidence_chunk_id=CHUNK_2_ID, rank=1, score=0.8),
            make_ranked_evidence_item(evidence_chunk_id=CHUNK_3_ID, rank=2, score=0.7),
        ],
        "warnings": [],
        "missing_evidence_indicators": False,
        "provenance": make_provenance(),
        "checksum": "fixture-bundle-checksum",
        "is_synthetic": True,
        "created_at": FIXTURE_TIME,
        "disclosure": "Synthetic fixture evidence bundle disclosure.",
    }
    defaults.update(overrides)
    return EvidenceBundle(**defaults)


def make_narrative_segment(**overrides: Any) -> AnalystNarrativeSegment:
    defaults: dict[str, Any] = {
        "segment_id": FIXTURE_SEGMENT_1_ID,
        "sequence_index": 0,
        "segment_kind": AnalystSegmentKind.SUPPORTING_SYNTHESIS,
        "text": _DEFAULT_SEGMENT_TEXT,
        "cited_citation_ids": (CITATION_1_ID,),
    }
    defaults.update(overrides)
    return AnalystNarrativeSegment(**defaults)


def make_analyst_output(**overrides: Any) -> AnalystOutput:
    """A fully valid, fully-grounded ``AnalystOutput`` matching
    ``packet_fixtures.build_fixture_bundle()``'s packet/claims/citations:
    ``should_abstain``/``abstention_reason_codes``/``uncertainty_lower``/
    ``uncertainty_upper`` mirror ``packet_fixtures.make_packet()``'s own
    defaults exactly, and its one default segment cites ``CITATION_1_ID``,
    which belongs to the packet's highest-support claim
    (``CLAIM_HIGH_A_ID``).
    """
    defaults: dict[str, Any] = {
        "output_id": FIXTURE_OUTPUT_ID,
        "schema_version": "1.0",
        "human_review_packet_id": FIXTURE_PACKET_ID,
        "attempt_id": FIXTURE_ATTEMPT_ID,
        "segments": (make_narrative_segment(),),
        "should_abstain": False,
        "abstention_reason_codes": (),
        "uncertainty_lower": 0.2,
        "uncertainty_upper": 0.4,
        "provider_id": "deterministic",
        "provider_adapter_version": "deterministic-provider-v1",
        "provider_model_id": "deterministic-template-v1",
        "prompt_id": "analyst_v1",
        "prompt_version": "1.0",
        "context_builder_version": "context-builder-v1",
        "generator_version": "analyst-agent-v1",
        "input_context_hash": "fixture-input-context-hash",
        "normalized_output_hash": "fixture-normalized-output-hash",
        "finish_reason": "deterministic_complete",
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": ANALYST_DISCLOSURE_TEXT,
        "checksum": "fixture-output-checksum",
    }
    defaults.update(overrides)
    return AnalystOutput(**defaults)


def make_verify_kwargs(**overrides: Any) -> dict[str, Any]:
    """Returns a full, valid keyword-argument dict for
    ``app.analyst.verifier.verify()`` representing one fully-grounded
    scenario in which every one of the nineteen checks passes.

    Callers override exactly the top-level keyword(s) needed to isolate one
    check's negative fixture (a shallow ``dict.update``, matching every
    other ``make_*`` factory in this fixture package's convention) --
    never a deep merge.
    """
    packet, claims, citations, links = build_fixture_bundle()
    defaults: dict[str, Any] = {
        "analyst_output": make_analyst_output(),
        "human_review_packet": packet,
        "claims": tuple(claims),
        "citations": tuple(citations),
        "claim_evidence_links": tuple(links),
        "evidence_bundle": make_evidence_bundle(),
        "context_budget": make_context_budget(),
        "resolved_explanation_id": FIXTURE_EXPLANATION_ID,
        "verifier_version": FIXTURE_VERIFIER_VERSION,
        "verification_id": FIXTURE_VERIFICATION_ID,
        "created_at": FIXTURE_TIME,
        "provenance": make_provenance(),
        "disclosure": ANALYST_DISCLOSURE_TEXT,
    }
    defaults.update(overrides)
    return defaults
