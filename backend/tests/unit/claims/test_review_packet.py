"""Unit tests for ``app.claims.review_packet`` (ADR-0013, Task 5A-4B):
deterministic claim construction (support/uncertainty states, insufficient-
evidence behaviour), the constructed-fixture contradicting-evidence-
preservation test, and ``HumanReviewPacket`` composition (read-only with
respect to the Phase 2 review workflow).
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.claims.review_packet import (
    compose_human_review_packet,
    construct_claims,
    construct_claims_for_rules_assessment,
)
from app.schemas.claims import AnalysisClaim, EvidenceCitation
from app.schemas.enums import ClaimType, EvidentiaryStance, ExplanationKind, ReviewStatus, RiskTier
from app.schemas.explanation import ExplanationPacket
from app.schemas.retrieval import EvidenceBundle
from tests.unit.schemas.factories import (
    make_assessment,
    make_evidence_bundle,
    make_evidence_citation,
    make_human_review,
    make_provenance,
    make_ranked_evidence_item,
)

_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _logistic_explanation(**overrides: Any) -> ExplanationPacket:
    defaults: dict[str, Any] = {
        "explanation_id": uuid4(),
        "schema_version": "explanation-packet-v1",
        "explanation_kind": ExplanationKind.LOGISTIC_REGRESSION,
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "model_id": uuid4(),
        "model_version": "v1",
        "training_run_id": uuid4(),
        "raw_probability": 0.6,
        "calibrated_probability": 0.55,
        "threshold": 0.5,
        "calibration_present": True,
        "uncertainty_lower": 0.4,
        "uncertainty_upper": 0.7,
        "should_abstain": False,
        "provenance": make_provenance(),
        "created_at": _TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    return ExplanationPacket(**defaults)


def _bundle_with_stances(
    *, dataset_snapshot_id: Any, scenario_id: Any, stances: list[EvidentiaryStance]
) -> EvidenceBundle:
    items = [
        make_ranked_evidence_item(rank=index, classification=stance)
        for index, stance in enumerate(stances)
    ]
    return make_evidence_bundle(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id, items=items
    )


def _find_support_claim(claims: list[AnalysisClaim]) -> AnalysisClaim:
    return next(claim for claim in claims if claim.claim_type == ClaimType.EVIDENCE_SUPPORT)


def _citations_for(bundle: EvidenceBundle) -> list[EvidenceCitation]:
    return [
        make_evidence_citation(
            chunk_id=item.evidence_chunk_id,
            document_id=item.evidence_document_id,
            classification=item.classification,
        )
        for item in bundle.items
    ]


def test_construct_claims_always_includes_risk_summary_and_evidence_support() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING],
    )
    citations = _citations_for(bundle)
    claims = construct_claims(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        assessment_id=None,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    claim_types = [claim.claim_type for claim in claims]
    assert ClaimType.RISK_SUMMARY in claim_types
    assert ClaimType.EVIDENCE_SUPPORT in claim_types
    support_claim = _find_support_claim(claims)
    assert support_claim.has_sufficient_support is True
    assert support_claim.supporting_citation_ids == [citations[0].citation_id]


def test_construct_claims_is_deterministic_given_identical_inputs() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING],
    )
    citations = _citations_for(bundle)
    kwargs: dict[str, Any] = dict(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        assessment_id=None,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    first = construct_claims(**kwargs)
    second = construct_claims(**kwargs)
    assert [claim.claim_text for claim in first] == [claim.claim_text for claim in second]
    assert [claim.claim_type for claim in first] == [claim.claim_type for claim in second]


def test_construct_claims_marks_insufficient_support_when_no_supporting_citations() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.NEUTRAL],
    )
    citations = _citations_for(bundle)
    claims = construct_claims(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        assessment_id=None,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    support_claim = _find_support_claim(claims)
    assert support_claim.has_sufficient_support is False
    assert support_claim.insufficient_support_reason is not None
    assert any(claim.claim_type == ClaimType.INSUFFICIENT_EVIDENCE for claim in claims)


def test_construct_claims_preserves_contradicting_citation_constructed_fixture() -> None:
    """Constructed-fixture test (plan section S/T): a document authored
    ``evidentiary_stance=CONTRADICTING`` survives into ``EvidenceBundle
    .items`` and into the resulting claim's ``contradicting_citation_ids``
    -- not merely asserted in prose."""
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING, EvidentiaryStance.CONTRADICTING],
    )
    assert any(item.classification == EvidentiaryStance.CONTRADICTING for item in bundle.items)
    citations = _citations_for(bundle)
    contradicting_citation_id = next(
        citation.citation_id
        for citation, item in zip(citations, bundle.items, strict=True)
        if item.classification == EvidentiaryStance.CONTRADICTING
    )
    claims = construct_claims(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        assessment_id=None,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    support_claim = _find_support_claim(claims)
    assert contradicting_citation_id in support_claim.contradicting_citation_ids


def test_construct_claims_adds_uncertainty_note_when_band_present() -> None:
    explanation = _logistic_explanation(uncertainty_lower=0.3, uncertainty_upper=0.6)
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING],
    )
    citations = _citations_for(bundle)
    claims = construct_claims(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        assessment_id=None,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    assert any(claim.claim_type == ClaimType.UNCERTAINTY_NOTE for claim in claims)


def test_construct_claims_rejects_citations_length_mismatch() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING],
    )
    with pytest.raises(ValueError, match="one entry per evidence_bundle.items"):
        construct_claims(
            explanation=explanation,
            evidence_bundle=bundle,
            citations=[],
            dataset_snapshot_id=bundle.dataset_snapshot_id,
            scenario_id=bundle.scenario_id,
            assessment_id=None,
            created_at=_TIME,
            provenance_factory=lambda _record_id: make_provenance(),
            claim_id_factory=uuid4,
        )


def test_construct_claims_for_rules_assessment_uses_assessment_risk_fields() -> None:
    # risk_score/risk_tier are pinned explicitly (rather than left at
    # make_assessment()'s defaults) so the expected claim_text below can be
    # hand-pinned as an independently meaningful literal, matching this
    # project's established hand-pinning convention (mirrors
    # test_templates.py::test_risk_summary_rules_text_is_deterministic_and_hand_pinned's
    # identical risk_score=0.4321/risk_tier=moderate fixture) -- this
    # replaces a prior, tautological `... or True` assertion that could
    # never fail regardless of claim_text's contents.
    assessment = make_assessment(risk_score=0.4321, risk_tier=RiskTier.MODERATE)
    bundle = _bundle_with_stances(
        dataset_snapshot_id=uuid4(),
        scenario_id=uuid4(),
        stances=[EvidentiaryStance.SUPPORTING],
    )
    citations = _citations_for(bundle)
    claims = construct_claims_for_rules_assessment(
        assessment=assessment,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=bundle.dataset_snapshot_id,
        scenario_id=bundle.scenario_id,
        created_at=_TIME,
        provenance_factory=lambda _record_id: make_provenance(),
        claim_id_factory=uuid4,
    )
    risk_claim = next(claim for claim in claims if claim.claim_type == ClaimType.RISK_SUMMARY)
    assert risk_claim.claim_text == (
        "The deterministic rules-based risk score for this assessment is 0.4321, "
        "corresponding to risk tier moderate."
    )
    assert all(claim.assessment_id == assessment.assessment_id for claim in claims)


def test_compose_human_review_packet_never_writes_human_review_and_reflects_existing_one() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[EvidentiaryStance.SUPPORTING],
    )
    packet_without_review = compose_human_review_packet(
        packet_id=uuid4(),
        schema_version="human-review-packet-v1",
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=None,
        human_review=None,
        created_at=_TIME,
        provenance=make_provenance(),
    )
    assert packet_without_review.decision is None
    assert packet_without_review.reviewer_id is None

    review = make_human_review(
        assessment_id=uuid4(), decision=ReviewStatus.APPROVED, reviewer_id="analyst-9"
    )
    packet_with_review = compose_human_review_packet(
        packet_id=uuid4(),
        schema_version="human-review-packet-v1",
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=None,
        human_review=review,
        created_at=_TIME,
        provenance=make_provenance(),
    )
    assert packet_with_review.decision == ReviewStatus.APPROVED
    assert packet_with_review.reviewer_id == "analyst-9"
    assert packet_with_review.rationale == review.rationale
    assert packet_with_review.decided_at == review.reviewed_at


def test_compose_human_review_packet_denormalizes_supporting_and_contradicting_counts() -> None:
    explanation = _logistic_explanation()
    bundle = _bundle_with_stances(
        dataset_snapshot_id=explanation.dataset_snapshot_id,
        scenario_id=explanation.scenario_id,
        stances=[
            EvidentiaryStance.SUPPORTING,
            EvidentiaryStance.SUPPORTING,
            EvidentiaryStance.CONTRADICTING,
        ],
    )
    packet = compose_human_review_packet(
        packet_id=uuid4(),
        schema_version="human-review-packet-v1",
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=None,
        human_review=None,
        created_at=_TIME,
        provenance=make_provenance(),
    )
    assert packet.supporting_evidence_count == 2
    assert packet.contradicting_evidence_count == 1


def test_compose_human_review_packet_never_imports_or_calls_submit_review() -> None:
    """Structural proof that packet generation alone cannot change
    ``review_status``: ``app.claims.review_packet`` contains no *call* to
    ``submit_review`` or construction of a ``HumanReview`` anywhere in its
    actual code (it is a pure view composer, never a workflow mutator).

    AST-based (not a naive substring search): this module's own docstring
    legitimately *mentions* "submit_review()"/"HumanReview" in prose
    explaining this exact read-only guarantee -- a plain
    ``"submit_review" not in source`` check would false-positive on its own
    documentation, mirroring
    ``test_retrieval_evaluation_isolation.py``'s identical AST-based
    precedent.
    """
    import ast
    import inspect

    from app.claims import review_packet

    source = inspect.getsource(review_packet)
    tree = ast.parse(source)

    called_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                called_names.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                called_names.add(node.func.attr)

    assert "submit_review" not in called_names
    assert "HumanReview" not in called_names
