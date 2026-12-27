"""Hand-pinned, fully synthetic ``HumanReviewPacket``/``AnalysisClaim``/
``EvidenceCitation``/``ClaimEvidenceLink`` fixture data (Phase 6 Task 6B,
ADR-0014), shared by ``test_context_builder.py`` and
``test_deterministic_provider.py`` so both exercise the same
packet -> built request -> generated result pipeline end to end, mirroring
``backend/tests/unit/schemas/test_analyst_schema.py``'s ``make_provenance``/
``make_context_budget`` factory-function style.

Every entity, id, and text value below is fully synthetic per
``docs/safety-and-scope.md``.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.schemas.claims import (
    HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
    AnalysisClaim,
    ClaimEvidenceLink,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    RiskTier,
)
from app.schemas.provenance import Provenance

FIXTURE_TIME = datetime(2026, 1, 1, tzinfo=UTC)

FIXTURE_PACKET_ID = UUID("c0000000-0000-4000-8000-000000000001")
FIXTURE_DATASET_SNAPSHOT_ID = UUID("c0000000-0000-4000-8000-000000000002")
FIXTURE_SCENARIO_ID = UUID("c0000000-0000-4000-8000-000000000003")
FIXTURE_EXPLANATION_ID = UUID("c0000000-0000-4000-8000-000000000004")
FIXTURE_EVIDENCE_BUNDLE_ID = UUID("c0000000-0000-4000-8000-000000000005")

CLAIM_HIGH_A_ID = UUID("c0000000-0000-4000-8000-000000000010")
CLAIM_HIGH_B_ID = UUID("c0000000-0000-4000-8000-000000000011")
CLAIM_MEDIUM_ID = UUID("c0000000-0000-4000-8000-000000000012")

CITATION_1_ID = UUID("c0000000-0000-4000-8000-000000000020")
CITATION_2_ID = UUID("c0000000-0000-4000-8000-000000000021")
CITATION_3_ID = UUID("c0000000-0000-4000-8000-000000000022")

CHUNK_1_ID = UUID("c0000000-0000-4000-8000-000000000030")
CHUNK_2_ID = UUID("c0000000-0000-4000-8000-000000000031")
CHUNK_3_ID = UUID("c0000000-0000-4000-8000-000000000032")

DOCUMENT_1_ID = UUID("c0000000-0000-4000-8000-000000000040")


def make_provenance(**overrides: Any) -> Provenance:
    defaults: dict[str, Any] = {
        "source_system": "analyst-fixture",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": FIXTURE_TIME,
    }
    defaults.update(overrides)
    return Provenance(**defaults)


def make_packet(**overrides: Any) -> HumanReviewPacket:
    """A representative, fully valid ``HumanReviewPacket`` on the
    deterministic-rules explanation path (fewer required fields than the
    logistic-regression path -- sufficient for context-builder/provider
    fixtures, which never branch on ``explanation_kind`` beyond reading it)."""
    defaults: dict[str, Any] = {
        "packet_id": FIXTURE_PACKET_ID,
        "schema_version": "1.0",
        "dataset_snapshot_id": FIXTURE_DATASET_SNAPSHOT_ID,
        "scenario_id": FIXTURE_SCENARIO_ID,
        "assessment_id": None,
        "explanation_id": FIXTURE_EXPLANATION_ID,
        "evidence_bundle_id": FIXTURE_EVIDENCE_BUNDLE_ID,
        "explanation_kind": ExplanationKind.DETERMINISTIC_RULES,
        "risk_score": 0.62,
        "risk_tier": RiskTier.HIGH,
        "threshold": None,
        "should_abstain": False,
        "abstention_reason_codes": (),
        "uncertainty_lower": 0.2,
        "uncertainty_upper": 0.4,
        "supporting_evidence_count": 3,
        "contradicting_evidence_count": 0,
        "missing_evidence_indicators": False,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
        "disclosure": HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
        "checksum": "fixture-packet-checksum",
    }
    defaults.update(overrides)
    return HumanReviewPacket(**defaults)


def make_claim(**overrides: Any) -> AnalysisClaim:
    defaults: dict[str, Any] = {
        "claim_id": CLAIM_HIGH_A_ID,
        "claim_type": ClaimType.EVIDENCE_SUPPORT,
        "claim_text": "Two supporting records were retrieved for this assessment.",
        "support_level": EvidenceReliability.HIGH,
        "supporting_citation_ids": [CITATION_1_ID, CITATION_2_ID],
        "contradicting_citation_ids": [],
        "has_sufficient_support": True,
        "insufficient_support_reason": None,
        "generator_id": "deterministic-claim-generator",
        "generator_version": "claim-templates-v1",
        "provenance": make_provenance(),
        "dataset_snapshot_id": FIXTURE_DATASET_SNAPSHOT_ID,
        "scenario_id": FIXTURE_SCENARIO_ID,
        "assessment_id": None,
        "is_synthetic": True,
    }
    defaults.update(overrides)
    return AnalysisClaim(**defaults)


def make_citation(**overrides: Any) -> EvidenceCitation:
    defaults: dict[str, Any] = {
        "citation_id": CITATION_1_ID,
        "chunk_id": CHUNK_1_ID,
        "document_id": DOCUMENT_1_ID,
        "quoted_excerpt": "A field sensor reported an unconfirmed logistics anomaly near the site.",
        "source_chunk_checksum": "fixture-chunk-checksum-1",
        "retrieval_score": 0.75,
        "classification": EvidentiaryStance.SUPPORTING,
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
    }
    defaults.update(overrides)
    return EvidenceCitation(**defaults)


def make_link(**overrides: Any) -> ClaimEvidenceLink:
    defaults: dict[str, Any] = {
        "link_id": UUID("c0000000-0000-4000-8000-000000000050"),
        "claim_id": CLAIM_HIGH_A_ID,
        "citation_id": CITATION_1_ID,
        "relationship": ClaimEvidenceRelationship.SUPPORTS,
        "link_version": "link-v1",
        "is_synthetic": True,
        "provenance": make_provenance(),
        "created_at": FIXTURE_TIME,
    }
    defaults.update(overrides)
    return ClaimEvidenceLink(**defaults)


def build_fixture_bundle() -> (
    tuple[HumanReviewPacket, list[AnalysisClaim], list[EvidenceCitation], list[ClaimEvidenceLink]]
):
    """A representative, hand-pinned three-claim/three-citation bundle,
    exactly the ``HumanReviewPacketRepository.get``-shaped tuple.

    **Expected deterministic claim order** (support_level descending,
    citation count descending, claim_id ascending tie-break):
    ``CLAIM_HIGH_A_ID`` (HIGH, 2 citations) -> ``CLAIM_HIGH_B_ID`` (HIGH,
    1 citation) -> ``CLAIM_MEDIUM_ID`` (MEDIUM, 1 citation).

    **Expected deduplicated linked-citation order** (first-seen, in the
    above claim order, supporting ids before contradicting ids per claim):
    ``CITATION_1_ID``, ``CITATION_2_ID`` (from ``CLAIM_HIGH_A_ID``), then
    ``CITATION_3_ID`` (from ``CLAIM_HIGH_B_ID``); ``CLAIM_MEDIUM_ID``'s own
    ``CITATION_1_ID`` reference is already seen and contributes no new
    entry.
    """
    packet = make_packet()

    claim_high_a = make_claim(
        claim_id=CLAIM_HIGH_A_ID,
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_1_ID, CITATION_2_ID],
        contradicting_citation_ids=[],
        claim_text="Two supporting records were retrieved for this assessment.",
    )
    claim_high_b = make_claim(
        claim_id=CLAIM_HIGH_B_ID,
        support_level=EvidenceReliability.HIGH,
        supporting_citation_ids=[CITATION_3_ID],
        contradicting_citation_ids=[],
        claim_text="One additional supporting record was retrieved for this assessment.",
    )
    claim_medium = make_claim(
        claim_id=CLAIM_MEDIUM_ID,
        claim_type=ClaimType.UNCERTAINTY_NOTE,
        support_level=EvidenceReliability.MEDIUM,
        supporting_citation_ids=[CITATION_1_ID],
        contradicting_citation_ids=[],
        claim_text="This assessment's stated uncertainty band spans a moderate range.",
    )
    claims = [claim_high_a, claim_high_b, claim_medium]

    citation_1 = make_citation(
        citation_id=CITATION_1_ID,
        chunk_id=CHUNK_1_ID,
        quoted_excerpt="A field sensor reported an unconfirmed logistics anomaly near the site.",
        source_chunk_checksum="fixture-chunk-checksum-1",
    )
    citation_2 = make_citation(
        citation_id=CITATION_2_ID,
        chunk_id=CHUNK_2_ID,
        quoted_excerpt="A liaison report corroborated the same logistics anomaly independently.",
        source_chunk_checksum="fixture-chunk-checksum-2",
    )
    citation_3 = make_citation(
        citation_id=CITATION_3_ID,
        chunk_id=CHUNK_3_ID,
        quoted_excerpt="An open-source note referenced a related posture change nearby.",
        source_chunk_checksum="fixture-chunk-checksum-3",
    )
    citations = [citation_1, citation_2, citation_3]

    links = [
        make_link(
            link_id=UUID("c0000000-0000-4000-8000-000000000050"),
            claim_id=CLAIM_HIGH_A_ID,
            citation_id=CITATION_1_ID,
        ),
        make_link(
            link_id=UUID("c0000000-0000-4000-8000-000000000051"),
            claim_id=CLAIM_HIGH_A_ID,
            citation_id=CITATION_2_ID,
        ),
        make_link(
            link_id=UUID("c0000000-0000-4000-8000-000000000052"),
            claim_id=CLAIM_HIGH_B_ID,
            citation_id=CITATION_3_ID,
        ),
        make_link(
            link_id=UUID("c0000000-0000-4000-8000-000000000053"),
            claim_id=CLAIM_MEDIUM_ID,
            citation_id=CITATION_1_ID,
        ),
    ]

    return packet, claims, citations, links
