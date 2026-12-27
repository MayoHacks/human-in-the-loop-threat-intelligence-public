"""Field-completeness and evaluation-truth-isolation (layer 5/5) test for
the Phase 5A explanation-packet mapper (ADR-0013, Task 5A-5). Builds a real
``ExplanationPacket``/``RuleExplanationComponent`` aggregate via the actual,
unmodified ``compute_rule_explanation``/``assemble_rules_packet`` pipeline
(mirrors ``test_review_packet_service.py``'s "real service, not a hand-built
stub" convention)."""

from datetime import UTC, datetime
from uuid import uuid4

from app.adapters.postgres.retrieval_mappers import recompute_explanation_checksum
from app.api.v1.mappers.explanations import explanation_packet_to_response
from app.api.v1.schemas.explanations import ExplanationPacketResponse
from app.explanation.packet import assemble_rules_packet
from app.explanation.rules_explainer import compute_rule_explanation
from app.schemas.metadata_visibility import assert_no_evaluation_only_fields
from app.schemas.provenance import Provenance
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)

_CREATED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def test_explanation_packet_to_response_field_completeness_and_values() -> None:
    assessment = build_adversarial_affiliation_assessment()
    explanation = compute_rule_explanation(assessment)
    explanation_id = uuid4()
    provenance = Provenance(
        source_system="test-fixture",
        source_id=str(explanation_id),
        retrieved_or_ingested_at=_CREATED_AT,
    )
    packet, rule_components = assemble_rules_packet(
        explanation,
        explanation_id=explanation_id,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=provenance,
        created_at=_CREATED_AT,
    )
    checksum = recompute_explanation_checksum(packet, [], rule_components)
    packet = packet.model_copy(update={"checksum": checksum})

    response = explanation_packet_to_response(packet, [], rule_components)

    assert set(type(response).model_fields) == {
        "explanation_id",
        "schema_version",
        "explanation_kind",
        "explanation_generator_id",
        "explanation_generator_version",
        "dataset_snapshot_id",
        "scenario_id",
        "assessment_id",
        "model_id",
        "model_version",
        "training_run_id",
        "ruleset_id",
        "ruleset_version",
        "retrieval_run_id",
        "evidence_bundle_id",
        "raw_probability",
        "calibrated_probability",
        "threshold",
        "calibration_present",
        "uncertainty_lower",
        "uncertainty_upper",
        "should_abstain",
        "abstention_reason_codes",
        "abstention_rationale",
        "warnings",
        "is_synthetic",
        "created_at",
        "disclosure",
        "checksum",
        "provenance",
        "feature_contributions",
        "rule_components",
    }
    assert response.explanation_id == packet.explanation_id
    assert response.checksum == packet.checksum
    assert response.disclosure == packet.disclosure
    assert not response.feature_contributions
    assert len(response.rule_components) == len(rule_components)


def test_explanation_packet_response_never_leaks_an_evaluation_only_field() -> None:
    assert_no_evaluation_only_fields(set(ExplanationPacketResponse.model_fields))
