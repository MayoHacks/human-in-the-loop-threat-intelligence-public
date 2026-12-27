"""Pure-assembler aggregate-invariant tests (ADR-0013, Task 5A-4A, plan
section H's aggregate invariant, "enforced in two places"). The repository-
boundary counterpart of these same cases lives in
``tests/integration/test_explanation_services.py``/
``tests/db/test_explanation_persistence.py``."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.explanation.logistic_explainer import compute_explanation
from app.explanation.packet import assemble_logistic_packet, assemble_rules_packet
from app.explanation.rules_explainer import compute_rule_explanation
from app.repositories.errors import ExplanationAggregateError
from app.schemas.enums import RuleComponentKind
from app.schemas.explanation import LogisticExplanation, RuleBasedExplanation
from app.schemas.provenance import Provenance
from app.training.predictor_adapter import TrainedModelPredictorAdapter
from tests.fixtures.explanation.logistic_explanation_fixtures import (
    build_calibrated_model,
    build_fixture_predictor_input,
)
from tests.fixtures.explanation.rules_explanation_fixtures import (
    build_adversarial_affiliation_assessment,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(
        source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME
    )


def _real_logistic_explanation() -> LogisticExplanation:
    adapter = TrainedModelPredictorAdapter(build_calibrated_model())
    detail = adapter.explain(build_fixture_predictor_input())
    return compute_explanation(detail)


def _real_rule_explanation() -> RuleBasedExplanation:
    return compute_rule_explanation(build_adversarial_affiliation_assessment())


def test_assemble_logistic_packet_accepted_case_returns_features_only() -> None:
    packet, feature_contributions = assemble_logistic_packet(
        _real_logistic_explanation(),
        explanation_id=uuid4(),
        dataset_snapshot_id=uuid4(),
        scenario_id=uuid4(),
        model_id=uuid4(),
        training_run_id=uuid4(),
        retrieval_run_id=None,
        evidence_bundle_id=None,
        provenance=_provenance(),
        created_at=FIXED_TIME,
    )
    assert packet.explanation_kind.value == "logistic_regression"
    assert len(feature_contributions) == 2
    assert all(value.explanation_id == packet.explanation_id for value in feature_contributions)


def test_assemble_rules_packet_accepted_case_returns_components_only() -> None:
    packet, rule_components = assemble_rules_packet(
        _real_rule_explanation(),
        explanation_id=uuid4(),
        provenance=_provenance(),
        created_at=FIXED_TIME,
    )
    assert packet.explanation_kind.value == "deterministic_rules"
    assert len(rule_components) == 5
    assert all(value.explanation_id == packet.explanation_id for value in rule_components)


def test_assemble_logistic_packet_rejects_zero_feature_contributions() -> None:
    explanation = _real_logistic_explanation().model_copy(
        update={"feature_contributions": (), "feature_contribution_sentences": ()}
    )
    with pytest.raises(ExplanationAggregateError):
        assemble_logistic_packet(
            explanation,
            explanation_id=uuid4(),
            dataset_snapshot_id=uuid4(),
            scenario_id=uuid4(),
            model_id=uuid4(),
            training_run_id=uuid4(),
            retrieval_run_id=None,
            evidence_bundle_id=None,
            provenance=_provenance(),
            created_at=FIXED_TIME,
        )


def test_assemble_rules_packet_rejects_zero_components() -> None:
    # RuleBasedExplanation's own construction-time validator forbids a
    # non-full-five-slot components tuple, so this bypasses Pydantic
    # validation deliberately (model_construct), exactly mirroring how a
    # Postgres raw-statement bypass simulates corrupted persisted state --
    # this proves assemble_rules_packet's own defensive completeness check,
    # not merely restating RuleBasedExplanation's own guarantee.
    valid = _real_rule_explanation()
    empty = RuleBasedExplanation.model_construct(
        assessment_id=valid.assessment_id,
        ruleset_id=valid.ruleset_id,
        ruleset_version=valid.ruleset_version,
        components=(),
        uncertainty_lower=valid.uncertainty_lower,
        uncertainty_upper=valid.uncertainty_upper,
        review_status_rationale=valid.review_status_rationale,
    )
    with pytest.raises(ExplanationAggregateError):
        assemble_rules_packet(
            empty,
            explanation_id=uuid4(),
            provenance=_provenance(),
            created_at=FIXED_TIME,
        )


def test_rule_component_kind_catalog_has_five_members() -> None:
    assert len(RuleComponentKind) == 5
