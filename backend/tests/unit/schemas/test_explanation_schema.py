"""``ExplanationPacket``/``FeatureContribution``/``RuleExplanationComponent``
schema-level tests (ADR-0013, Task 5A-4A, plan sections H/S):
``FiniteFloat``/``NonActionableText`` construction-time rejection, the
assessment-or-model pairing invariant, and the schema-field-presence test.
"""

import math
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.enums import ExplanationKind, RuleComponentKind
from app.schemas.explanation import (
    ExplanationPacket,
    FeatureContribution,
    RuleExplanationComponent,
)
from app.schemas.provenance import Provenance

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME)


def _make_feature_contribution(**overrides: Any) -> FeatureContribution:
    defaults: dict[str, Any] = {
        "feature_contribution_id": uuid4(),
        "explanation_id": uuid4(),
        "feature_position": 0,
        "feature_name": "feature_a",
        "feature_set_version": "v1",
        "raw_value": 1.0,
        "preprocessed_value": 1.0,
        "coefficient": 0.5,
        "contribution": 0.5,
    }
    defaults.update(overrides)
    return FeatureContribution(**defaults)


def _make_rule_component(**overrides: Any) -> RuleExplanationComponent:
    defaults: dict[str, Any] = {
        "rule_component_id": uuid4(),
        "explanation_id": uuid4(),
        "rule_id": RuleComponentKind.CATEGORY_BASE_SEVERITY,
        "rule_version": "v1",
        "stable_order": 0,
        "triggered": True,
        "contribution": 0.3,
        "supporting_evidence_ids": (),
        "description": "Fixture rule description.",
    }
    defaults.update(overrides)
    return RuleExplanationComponent(**defaults)


def _make_logistic_packet(**overrides: Any) -> ExplanationPacket:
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
        "raw_probability": 0.5,
        "calibrated_probability": 0.5,
        "threshold": 0.5,
        "calibration_present": True,
        "should_abstain": False,
        "provenance": _provenance(),
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    return ExplanationPacket(**defaults)


def _make_rules_packet(**overrides: Any) -> ExplanationPacket:
    defaults: dict[str, Any] = {
        "explanation_id": uuid4(),
        "schema_version": "explanation-packet-v1",
        "explanation_kind": ExplanationKind.DETERMINISTIC_RULES,
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "assessment_id": uuid4(),
        "ruleset_id": "deterministic-rules-baseline",
        "ruleset_version": "v1",
        "should_abstain": False,
        "provenance": _provenance(),
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    return ExplanationPacket(**defaults)


# --- FiniteFloat construction-time rejection ---


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    "field", ["raw_value", "preprocessed_value", "coefficient", "contribution"]
)
def test_feature_contribution_rejects_non_finite_floats(field: str, bad_value: float) -> None:
    with pytest.raises(ValidationError):
        _make_feature_contribution(**{field: bad_value})


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -math.inf])
def test_rule_explanation_component_rejects_non_finite_contribution(bad_value: float) -> None:
    with pytest.raises(ValidationError):
        _make_rule_component(contribution=bad_value)


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    "field",
    [
        "raw_probability",
        "calibrated_probability",
        "threshold",
        "uncertainty_lower",
        "uncertainty_upper",
    ],
)
def test_explanation_packet_rejects_non_finite_floats(field: str, bad_value: float) -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(**{field: bad_value})


# --- NonActionableText construction-time rejection ---


def test_rule_explanation_component_description_rejects_operational_language() -> None:
    with pytest.raises(ValidationError):
        _make_rule_component(description="This factor's attack plan increases risk.")


def test_explanation_packet_abstention_rationale_rejects_causal_language() -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(
            should_abstain=True,
            abstention_reason_codes=("threshold_margin",),
            abstention_rationale="This abstention was caused by low confidence.",
        )


# --- Assessment-or-model pairing invariant (schema-construction-time) ---


def test_pairing_invariant_rejects_both_pairs_populated() -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(
            assessment_id=uuid4(), ruleset_id="deterministic-rules-baseline", ruleset_version="v1"
        )


def test_pairing_invariant_rejects_neither_pair_populated() -> None:
    with pytest.raises(ValidationError):
        _make_rules_packet(assessment_id=None, ruleset_id=None, ruleset_version=None)


def test_pairing_invariant_accepts_logistic_only() -> None:
    packet = _make_logistic_packet()
    assert packet.model_id is not None
    assert packet.assessment_id is None


def test_pairing_invariant_accepts_rules_only() -> None:
    packet = _make_rules_packet()
    assert packet.assessment_id is not None
    assert packet.model_id is None


# --- dataset_snapshot_id/scenario_id nullability invariant (Task 5A-4A
# test-only correction pass, closing a pre-commit-audit blocking finding:
# missing coverage for
# ExplanationPacket._check_dataset_snapshot_and_scenario_populated_for_logistic
# and the deliberately unconstrained DETERMINISTIC_RULES branch). ---


def test_logistic_rejects_missing_dataset_snapshot_id() -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(dataset_snapshot_id=None)


def test_logistic_rejects_missing_scenario_id() -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(scenario_id=None)


def test_logistic_requires_dataset_snapshot_and_scenario_populated() -> None:
    """Explicit, named happy-path assertion for this specific invariant
    (both fields populated is accepted) -- the reject side is covered by
    the two tests immediately above."""
    packet = _make_logistic_packet()
    assert packet.dataset_snapshot_id is not None
    assert packet.scenario_id is not None


def test_deterministic_rules_accepts_dataset_snapshot_and_scenario_both_none() -> None:
    """The current, actual default production behavior: a Phase 2
    Assessment carries no dataset-snapshot/scenario concept at all, so
    ExplainDeterministicAssessment.execute() never supplies these fields
    and they default to None (see
    app.schemas.explanation.ExplanationPacket's own field-level note)."""
    packet = _make_rules_packet(dataset_snapshot_id=None, scenario_id=None)
    assert packet.dataset_snapshot_id is None
    assert packet.scenario_id is None


def test_deterministic_rules_accepts_dataset_snapshot_and_scenario_both_populated() -> None:
    """The currently-untested forward-compatible branch
    assemble_rules_packet's own keyword parameters explicitly support
    (no production caller supplies this today, but the schema-level
    validator genuinely permits it) -- constructed here via direct
    ExplanationPacket construction through the _make_rules_packet factory,
    proving the domain contract, not merely the assembler, allows this."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    packet = _make_rules_packet(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    assert packet.dataset_snapshot_id == dataset_snapshot_id
    assert packet.scenario_id == scenario_id


def test_deterministic_rules_accepts_dataset_snapshot_populated_with_scenario_none() -> None:
    """Honest documentation of the REAL current behavior for a partial-
    population DETERMINISTIC_RULES packet (exactly one of the two fields
    populated): no validator forbids this today -- only
    _check_dataset_snapshot_and_scenario_populated_for_logistic exists, and
    it only fires for explanation_kind=LOGISTIC_REGRESSION. This test
    documents that current, explicit, permitted behavior; it deliberately
    does NOT add a new validator to reject it (that would be inventing a
    new rule, out of scope for this pass -- see this pass's own stop-
    condition discipline). Observation for the requester: a partially-
    populated pair for DETERMINISTIC_RULES is arguably as inconsistent as
    the LOGISTIC_REGRESSION case the existing validator already guards
    against, and may be worth a follow-up validator in a future task, but
    that is a new-rule decision this pass does not make unilaterally."""
    packet = _make_rules_packet(dataset_snapshot_id=uuid4(), scenario_id=None)
    assert packet.dataset_snapshot_id is not None
    assert packet.scenario_id is None


# --- Schema-field-presence test ---


def test_schema_field_presence_on_all_three_types() -> None:
    packet = _make_logistic_packet()
    assert packet.is_synthetic is True
    assert packet.provenance is not None
    assert packet.created_at is not None
    assert packet.disclosure

    feature_contribution = _make_feature_contribution()
    assert feature_contribution.feature_contribution_id is not None
    assert feature_contribution.explanation_id is not None

    rule_component = _make_rule_component()
    assert rule_component.rule_component_id is not None
    assert rule_component.explanation_id is not None


# --- Deterministic-rules never abstains ---


def test_deterministic_rules_packet_rejects_should_abstain_true() -> None:
    with pytest.raises(ValidationError):
        _make_rules_packet(should_abstain=True)


# --- Uncertainty band ordering ---


def test_explanation_packet_rejects_inverted_uncertainty_band() -> None:
    with pytest.raises(ValidationError):
        _make_logistic_packet(uncertainty_lower=0.8, uncertainty_upper=0.2)


# --- Evaluation-truth isolation (plan section K/S's four-layer leakage test) ---


def _collect_keys_recursively(value: object, keys: set[str]) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            keys.add(key)
            _collect_keys_recursively(nested, keys)
    elif isinstance(value, list):
        for item in value:
            _collect_keys_recursively(item, keys)


def test_explanation_packet_model_dump_never_leaks_evaluation_only_fields() -> None:
    """Recursive serialization test against real ``ExplanationPacket
    .model_dump()`` output (reuses
    ``app.schemas.metadata_visibility.assert_no_evaluation_only_fields``,
    never a second, invented mechanism)."""
    from app.schemas.metadata_visibility import assert_no_evaluation_only_fields

    logistic_packet = _make_logistic_packet()
    rules_packet = _make_rules_packet()

    for packet in (logistic_packet, rules_packet):
        dumped = packet.model_dump(mode="json")
        keys: set[str] = set()
        _collect_keys_recursively(dumped, keys)
        assert_no_evaluation_only_fields(keys)


def test_feature_contribution_and_rule_component_model_dump_never_leak_evaluation_only_fields() -> (
    None
):
    from app.schemas.metadata_visibility import assert_no_evaluation_only_fields

    feature_contribution = _make_feature_contribution()
    rule_component = _make_rule_component()

    for model in (feature_contribution, rule_component):
        dumped = model.model_dump(mode="json")
        keys: set[str] = set()
        _collect_keys_recursively(dumped, keys)
        assert_no_evaluation_only_fields(keys)
