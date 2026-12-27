"""Unit tests for ``app.schemas.claims`` (ADR-0013, Task 5A-4B):
``AnalysisClaim``/``EvidenceCitation``/``ClaimEvidenceLink``/
``HumanReviewPacket`` field validation, allowlisted ``claim_type``,
non-actionable/non-causal language rejection, insufficient-evidence
handling, and evaluation-truth isolation (layer 4/5 of section K's
leakage test).
"""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.claims import AnalysisClaim, ClaimEvidenceLink, EvidenceCitation, HumanReviewPacket
from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS
from app.schemas.enums import ClaimType, ExplanationKind, ReviewStatus
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from tests.unit.schemas.factories import (
    make_analysis_claim,
    make_claim_evidence_link,
    make_evidence_citation,
    make_human_review_packet,
)

# --- AnalysisClaim ---


def test_analysis_claim_constructs_with_valid_fields() -> None:
    claim = make_analysis_claim()
    assert claim.is_synthetic is True


def test_analysis_claim_is_frozen() -> None:
    claim = make_analysis_claim()
    with pytest.raises(ValidationError):
        claim.claim_text = "new text"


def test_analysis_claim_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_analysis_claim(unexpected_field="nope")


def test_analysis_claim_rejects_free_form_claim_type() -> None:
    with pytest.raises(ValidationError):
        make_analysis_claim(claim_type="not_a_real_type")


@pytest.mark.parametrize("claim_type", list(ClaimType))
def test_analysis_claim_accepts_every_allowlisted_claim_type(claim_type: ClaimType) -> None:
    claim = make_analysis_claim(claim_type=claim_type)
    assert claim.claim_type == claim_type


def test_analysis_claim_requires_insufficient_support_reason_when_unsupported() -> None:
    with pytest.raises(ValidationError, match="insufficient_support_reason is required"):
        make_analysis_claim(
            has_sufficient_support=False,
            insufficient_support_reason=None,
            supporting_citation_ids=[],
        )


def test_analysis_claim_rejects_insufficient_support_reason_when_supported() -> None:
    with pytest.raises(ValidationError, match="must be omitted"):
        make_analysis_claim(
            has_sufficient_support=True,
            insufficient_support_reason="should not be here",
        )


def test_analysis_claim_accepts_valid_insufficient_support_state() -> None:
    claim = make_analysis_claim(
        has_sufficient_support=False,
        insufficient_support_reason="No supporting evidence retrieved.",
        supporting_citation_ids=[],
    )
    assert claim.has_sufficient_support is False


def test_analysis_claim_rejects_sufficient_support_with_zero_citations() -> None:
    with pytest.raises(ValidationError, match="cannot be True with zero"):
        make_analysis_claim(has_sufficient_support=True, supporting_citation_ids=[])


@pytest.mark.parametrize("banned_phrase", BANNED_OPERATIONAL_SUBSTRINGS)
def test_analysis_claim_claim_text_rejects_every_denylisted_phrase(banned_phrase: str) -> None:
    with pytest.raises(ValidationError):
        make_analysis_claim(claim_text=f"This claim mentions {banned_phrase} in its text.")


def test_analysis_claim_claim_text_rejects_real_data_indicator() -> None:
    with pytest.raises(ValidationError):
        make_analysis_claim(claim_text="Contact analyst at test@example.com for more.")


def test_analysis_claim_contradicting_citation_ids_preserved_alongside_supporting() -> None:
    supporting = [uuid4()]
    contradicting = [uuid4(), uuid4()]
    claim = make_analysis_claim(
        supporting_citation_ids=supporting,
        contradicting_citation_ids=contradicting,
        has_sufficient_support=True,
    )
    assert claim.contradicting_citation_ids == contradicting


# --- EvidenceCitation ---


def test_evidence_citation_constructs_with_valid_fields() -> None:
    citation = make_evidence_citation()
    assert citation.is_synthetic is True
    assert citation.provenance is not None


def test_evidence_citation_is_frozen() -> None:
    citation = make_evidence_citation()
    with pytest.raises(ValidationError):
        citation.quoted_excerpt = "new"


def test_evidence_citation_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_evidence_citation(unexpected_field="nope")


# --- ClaimEvidenceLink ---


def test_claim_evidence_link_constructs_with_valid_fields() -> None:
    link = make_claim_evidence_link()
    assert link.is_synthetic is True
    assert link.provenance is not None


def test_claim_evidence_link_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_claim_evidence_link(unexpected_field="nope")


def test_claim_evidence_link_relationship_is_allowlisted() -> None:
    with pytest.raises(ValidationError):
        make_claim_evidence_link(relationship="context_only")


# --- HumanReviewPacket ---


def test_human_review_packet_constructs_with_valid_fields() -> None:
    packet = make_human_review_packet()
    assert packet.is_synthetic is True


def test_human_review_packet_is_frozen() -> None:
    packet = make_human_review_packet()
    with pytest.raises(ValidationError):
        packet.risk_score = 0.9


def test_human_review_packet_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        make_human_review_packet(unexpected_field="nope")


def test_human_review_packet_never_carries_claims_citations_or_links_as_fields() -> None:
    field_names = set(HumanReviewPacket.model_fields.keys())
    assert "claims" not in field_names
    assert "citations" not in field_names
    assert "links" not in field_names


def test_human_review_packet_carries_explanation_id_and_evidence_bundle_id_as_plain_uuids() -> None:
    packet = make_human_review_packet()
    from uuid import UUID

    assert isinstance(packet.explanation_id, UUID)
    assert isinstance(packet.evidence_bundle_id, UUID)


def test_human_review_packet_rejects_logistic_kind_missing_probability_fields() -> None:
    with pytest.raises(ValidationError, match="LOGISTIC_REGRESSION requires"):
        make_human_review_packet(
            explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
            raw_probability=None,
        )


def test_human_review_packet_rejects_rules_kind_with_probability_fields_populated() -> None:
    with pytest.raises(ValidationError, match="DETERMINISTIC_RULES requires"):
        make_human_review_packet(
            explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
            risk_score=0.4,
            risk_tier="moderate",
            raw_probability=0.5,
            calibrated_probability=0.5,
            model_version=None,
        )


def test_human_review_packet_accepts_valid_rules_kind_state() -> None:
    packet = make_human_review_packet(
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        raw_probability=None,
        calibrated_probability=None,
        model_version=None,
        risk_score=0.4,
        risk_tier="moderate",
        ruleset_version="v1",
    )
    assert packet.risk_score == 0.4


def test_human_review_packet_rejects_partial_human_decision_fields() -> None:
    with pytest.raises(ValidationError, match="all populated or all None"):
        make_human_review_packet(decision=ReviewStatus.APPROVED, reviewer_id=None)


def test_human_review_packet_accepts_fully_populated_human_decision() -> None:
    from datetime import UTC, datetime

    packet = make_human_review_packet(
        decision=ReviewStatus.APPROVED,
        reviewer_id="analyst-1",
        rationale="Looks correct.",
        decided_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    assert packet.decision == ReviewStatus.APPROVED


def test_human_review_packet_rejects_uncertainty_band_out_of_order() -> None:
    with pytest.raises(ValidationError, match="uncertainty_lower must not exceed"):
        make_human_review_packet(uncertainty_lower=0.8, uncertainty_upper=0.2)


# --- Evaluation-truth isolation (layer 4/5, plan section K) ---


# NOTE: HumanReviewPacket.rationale is deliberately excluded from the raw
# assert_no_evaluation_only_fields(...) call below -- it is the human
# reviewer's own stated rationale for their decision (the same established
# field name/concept as the pre-existing, already-committed
# HumanReview.rationale, app.schemas.review), a different concept from
# RetrievalGroundTruthLabel.rationale (the ground-truth label's own
# rationale) that happens to share the same English word.
# EVALUATION_ONLY_FIELD_NAMES's "rationale" entry refers to the latter;
# asserting it against HumanReviewPacket would be a false positive, not a
# genuine evaluation-truth leak -- mirroring EVALUATION_ONLY_FIELD_NAMES's
# own documented precedent of excluding names legitimately shared for
# unrelated reasons (scenario_id/is_synthetic/provenance). The two
# genuinely ground-truth-specific names (label_id/relevance_label) are
# still asserted absent explicitly.
_PACKET_EXCLUDED_FALSE_POSITIVE_NAMES = {"rationale"}


def test_claim_schemas_never_carry_an_evaluation_only_field_name() -> None:
    assert_no_evaluation_only_fields(set(AnalysisClaim.model_fields.keys()))
    assert_no_evaluation_only_fields(set(EvidenceCitation.model_fields.keys()))
    assert_no_evaluation_only_fields(set(ClaimEvidenceLink.model_fields.keys()))
    packet_fields = (
        set(HumanReviewPacket.model_fields.keys()) - _PACKET_EXCLUDED_FALSE_POSITIVE_NAMES
    )
    assert_no_evaluation_only_fields(packet_fields)
    assert "label_id" not in HumanReviewPacket.model_fields
    assert "relevance_label" not in HumanReviewPacket.model_fields


def test_claim_schemas_never_serialize_an_evaluation_only_field_name() -> None:
    claim = make_analysis_claim()
    citation = make_evidence_citation()
    packet = make_human_review_packet()
    assert_no_evaluation_only_fields(set(claim.model_dump().keys()))
    assert_no_evaluation_only_fields(set(citation.model_dump().keys()))
    packet_dump_keys = set(packet.model_dump().keys()) - _PACKET_EXCLUDED_FALSE_POSITIVE_NAMES
    assert_no_evaluation_only_fields(packet_dump_keys)
    assert "label_id" not in packet.model_dump()
    assert "relevance_label" not in packet.model_dump()
