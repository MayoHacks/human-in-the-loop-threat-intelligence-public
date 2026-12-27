"""Repository-contract tests for the Task 5A-4A ``ExplanationRepository``
(ADR-0013): ``add`` (aggregate-invariant-then-checksum-then-write order),
``get``, ``get_for_assessment``.

Written against the ``retrieval_bundle`` fixture (never a concrete adapter
class directly), so every test here runs identically against both the
in-memory and PostgreSQL adapters (adapter parity), mirroring
``test_retrieval_run_repositories.py``'s shape.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.postgres.retrieval_mappers import recompute_explanation_checksum
from app.repositories.errors import (
    ChecksumIntegrityError,
    DuplicateIdentifierError,
    ExplanationAggregateError,
    RecordNotFoundError,
)
from app.repositories.retrieval_bundle import RetrievalRepositoryBundle
from app.schemas.enums import ExplanationKind, RuleComponentKind
from app.schemas.explanation import ExplanationPacket, FeatureContribution, RuleExplanationComponent
from app.schemas.provenance import Provenance
from tests.contract.conftest import (
    EXPLANATION_TEST_ASSESSMENT_ID,
    EXPLANATION_TEST_MODEL_ID,
    EXPLANATION_TEST_TRAINING_RUN_ID,
)

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(source_system="test", source_id="test-1", retrieved_or_ingested_at=FIXED_TIME)


def _logistic_aggregate(
    **overrides: Any,
) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
    explanation_id = overrides.pop("explanation_id", uuid4())
    feature_contributions = [
        FeatureContribution(
            feature_contribution_id=uuid4(),
            explanation_id=explanation_id,
            feature_position=0,
            feature_name="feature_a",
            feature_set_version="v1",
            raw_value=1.0,
            preprocessed_value=1.0,
            coefficient=0.5,
            contribution=0.5,
        )
    ]
    defaults: dict[str, Any] = {
        "explanation_id": explanation_id,
        "schema_version": "explanation-packet-v1",
        "explanation_kind": ExplanationKind.LOGISTIC_REGRESSION,
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "model_id": EXPLANATION_TEST_MODEL_ID,
        "model_version": "v1",
        "training_run_id": EXPLANATION_TEST_TRAINING_RUN_ID,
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
    packet = ExplanationPacket(**defaults)
    checksum = recompute_explanation_checksum(packet, feature_contributions, [])
    packet = packet.model_copy(update={"checksum": checksum})
    return packet, feature_contributions, []


def _rules_aggregate(
    **overrides: Any,
) -> tuple[ExplanationPacket, list[FeatureContribution], list[RuleExplanationComponent]]:
    explanation_id = overrides.pop("explanation_id", uuid4())
    rule_components = [
        RuleExplanationComponent(
            rule_component_id=uuid4(),
            explanation_id=explanation_id,
            rule_id=kind,
            rule_version="v1",
            stable_order=index,
            triggered=index == 0,
            contribution=0.3 if index == 0 else 0.0,
            supporting_evidence_ids=(),
            description="Fixture rule description." if index == 0 else "Not triggered.",
        )
        for index, kind in enumerate(RuleComponentKind)
    ]
    defaults: dict[str, Any] = {
        "explanation_id": explanation_id,
        "schema_version": "explanation-packet-v1",
        "explanation_kind": ExplanationKind.DETERMINISTIC_RULES,
        "explanation_generator_id": "test-generator",
        "explanation_generator_version": "1.0.0",
        "assessment_id": EXPLANATION_TEST_ASSESSMENT_ID,
        "ruleset_id": "deterministic-rules-baseline",
        "ruleset_version": "v1",
        "should_abstain": False,
        "provenance": _provenance(),
        "created_at": FIXED_TIME,
        "disclosure": "Fixture disclosure.",
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    packet = ExplanationPacket(**defaults)
    checksum = recompute_explanation_checksum(packet, [], rule_components)
    packet = packet.model_copy(update={"checksum": checksum})
    return packet, [], rule_components


async def test_add_and_get_logistic_packet_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, rule_components = _logistic_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, loaded_features, loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet == packet
    assert loaded_features == feature_contributions
    assert loaded_rules == []


async def test_add_and_get_rules_packet_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, rule_components = _rules_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, loaded_features, loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet == packet
    assert loaded_features == []
    assert loaded_rules == rule_components


async def test_get_for_assessment_round_trips(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, rule_components = _rules_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    assert packet.assessment_id is not None
    loaded_packet, _loaded_features, loaded_rules = (
        await retrieval_bundle.explanations.get_for_assessment(packet.assessment_id)
    )
    assert loaded_packet == packet
    assert loaded_rules == rule_components


async def test_get_raises_record_not_found_for_unknown_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.explanations.get(uuid4())


async def test_get_for_assessment_raises_record_not_found_for_unknown_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    with pytest.raises(RecordNotFoundError):
        await retrieval_bundle.explanations.get_for_assessment(uuid4())


async def test_add_rejects_logistic_kind_with_rule_components_only(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    logistic_packet, _features, _rules = _logistic_aggregate()
    _rules_packet, _empty_features, rule_components = _rules_aggregate(
        explanation_id=logistic_packet.explanation_id
    )
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(logistic_packet, [], rule_components)


async def test_add_rejects_rules_kind_with_feature_contributions_only(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    rules_packet, _empty, _rules = _rules_aggregate()
    _logistic_packet, feature_contributions, _empty_rules = _logistic_aggregate(
        explanation_id=rules_packet.explanation_id
    )
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(rules_packet, feature_contributions, [])


async def test_add_rejects_logistic_kind_with_zero_children(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, _features, _rules = _logistic_aggregate()
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(packet, [], [])


async def test_add_rejects_rules_kind_with_zero_children(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, _features, _rules = _rules_aggregate()
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(packet, [], [])


async def test_add_rejects_logistic_kind_with_both_families_present(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    logistic_packet, feature_contributions, _empty = _logistic_aggregate()
    _rules_packet, _empty_features, rule_components = _rules_aggregate(
        explanation_id=logistic_packet.explanation_id
    )
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(
            logistic_packet, feature_contributions, rule_components
        )


async def test_add_rejects_child_with_conflicting_explanation_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, _rules = _logistic_aggregate()
    conflicting = feature_contributions[0].model_copy(update={"explanation_id": uuid4()})
    with pytest.raises(ExplanationAggregateError):
        await retrieval_bundle.explanations.add(packet, [conflicting], [])


async def test_add_rejects_mismatched_checksum(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, _rules = _logistic_aggregate()
    bad_packet = packet.model_copy(update={"checksum": "f" * 64})
    with pytest.raises(ChecksumIntegrityError):
        await retrieval_bundle.explanations.add(bad_packet, feature_contributions, [])


async def test_add_rejects_duplicate_explanation_id(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, _rules = _logistic_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, [])

    duplicate_packet, duplicate_features, _rules2 = _logistic_aggregate(
        explanation_id=packet.explanation_id
    )
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.explanations.add(duplicate_packet, duplicate_features, [])


async def test_add_rejects_duplicate_feature_contribution_id_under_a_different_packet(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    packet, feature_contributions, _rules = _logistic_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, [])

    other_packet, other_features, _rules2 = _logistic_aggregate()
    reused_id_feature = other_features[0].model_copy(
        update={"feature_contribution_id": feature_contributions[0].feature_contribution_id}
    )
    # Recompute the checksum against the mutated feature list so this test
    # isolates the duplicate-id rejection from a checksum-mismatch
    # rejection (mirrors _build_aggregate's identical isolation discipline
    # in test_retrieval_run_repositories.py).
    checksum = recompute_explanation_checksum(other_packet, [reused_id_feature], [])
    other_packet = other_packet.model_copy(update={"checksum": checksum})
    with pytest.raises(DuplicateIdentifierError):
        await retrieval_bundle.explanations.add(other_packet, [reused_id_feature], [])


# --- dataset_snapshot_id/scenario_id nullability invariant: mapper/
# repository round-trip parity (Task 5A-4A test-only correction pass,
# closing a pre-commit-audit blocking finding). Every test below runs
# against both the in-memory and PostgreSQL adapters via the
# ``retrieval_bundle`` fixture, matching this module's own adapter-parity
# convention (see module docstring). ---


async def test_add_and_get_logistic_packet_round_trips_dataset_snapshot_and_scenario(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Explicit, named assertion for the two audited fields specifically --
    test_add_and_get_logistic_packet_round_trips above already covers this
    via whole-object equality, but this names the invariant directly."""
    packet, feature_contributions, rule_components = _logistic_aggregate()
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, _loaded_features, _loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet.dataset_snapshot_id is not None
    assert loaded_packet.scenario_id is not None
    assert loaded_packet.dataset_snapshot_id == packet.dataset_snapshot_id
    assert loaded_packet.scenario_id == packet.scenario_id


async def test_add_and_get_rules_packet_round_trips_dataset_snapshot_and_scenario_both_none(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Today's actual default: ExplainDeterministicAssessment.execute()
    never supplies dataset_snapshot_id/scenario_id, so a DETERMINISTIC_RULES
    packet's None/None state must round-trip faithfully (already implicitly
    covered by test_add_and_get_rules_packet_round_trips' whole-object
    equality; named explicitly here)."""
    packet, feature_contributions, rule_components = _rules_aggregate(
        dataset_snapshot_id=None, scenario_id=None
    )
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, _loaded_features, _loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet.dataset_snapshot_id is None
    assert loaded_packet.scenario_id is None


async def test_add_and_get_rules_packet_round_trips_dataset_snapshot_and_scenario_both_populated(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """The previously-untested forward-compatible case: a DETERMINISTIC_RULES
    packet with both fields populated (no production caller supplies this
    today, but assemble_rules_packet's own keyword parameters explicitly
    support it for a future caller) persists and reloads faithfully through
    the real repository -- the ORM layer does not silently null these
    fields out or reject them."""
    dataset_snapshot_id = uuid4()
    scenario_id = uuid4()
    packet, feature_contributions, rule_components = _rules_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=scenario_id
    )
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, _loaded_features, _loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet.dataset_snapshot_id == dataset_snapshot_id
    assert loaded_packet.scenario_id == scenario_id


async def test_add_and_get_rules_packet_round_trips_partial_population_faithfully(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Confirms the mapper does not silently "fix" the partial-population
    state
    tests/unit/schemas/test_explanation_schema.py::test_deterministic_rules_accepts_dataset_snapshot_populated_with_scenario_none
    proves the domain layer currently permits (dataset_snapshot_id
    populated, scenario_id None, for DETERMINISTIC_RULES): it round-trips
    exactly as constructed, neither filling in the missing field nor
    nulling out the present one."""
    dataset_snapshot_id = uuid4()
    packet, feature_contributions, rule_components = _rules_aggregate(
        dataset_snapshot_id=dataset_snapshot_id, scenario_id=None
    )
    await retrieval_bundle.explanations.add(packet, feature_contributions, rule_components)

    loaded_packet, _loaded_features, _loaded_rules = await retrieval_bundle.explanations.get(
        packet.explanation_id
    )
    assert loaded_packet.dataset_snapshot_id == dataset_snapshot_id
    assert loaded_packet.scenario_id is None


# --- checksum sensitivity: dataset_snapshot_id/scenario_id are inside the
# checksum envelope (no existing per-field parametrized checksum-
# sensitivity test covers ExplanationPacket today -- unlike
# test_recompute_bundle_checksum_is_sensitive_to_each_canonical_field in
# tests/contract/test_retrieval_run_repositories.py, which covers
# EvidenceBundle only -- so these two focused, pure-function tests are
# added rather than a new full-field mutation matrix, out of scope for
# this test-only correction pass). ---


def test_recompute_explanation_checksum_is_sensitive_to_dataset_snapshot_id_none_vs_populated() -> (
    None
):
    packet, feature_contributions, rule_components = _rules_aggregate(
        dataset_snapshot_id=None, scenario_id=None
    )
    baseline = recompute_explanation_checksum(packet, feature_contributions, rule_components)

    mutated = packet.model_copy(update={"dataset_snapshot_id": uuid4()})
    mutated_checksum = recompute_explanation_checksum(
        mutated, feature_contributions, rule_components
    )
    assert mutated_checksum != baseline


def test_recompute_explanation_checksum_is_sensitive_to_scenario_id_none_vs_populated() -> None:
    packet, feature_contributions, rule_components = _rules_aggregate(
        dataset_snapshot_id=None, scenario_id=None
    )
    baseline = recompute_explanation_checksum(packet, feature_contributions, rule_components)

    mutated = packet.model_copy(update={"scenario_id": uuid4()})
    mutated_checksum = recompute_explanation_checksum(
        mutated, feature_contributions, rule_components
    )
    assert mutated_checksum != baseline


async def test_feature_position_order_preserved_on_load_regardless_of_insertion_order(
    retrieval_bundle: RetrievalRepositoryBundle,
) -> None:
    """Proves ordering is a stored, sorted property, not accidental
    insertion order -- feature rows are supplied out of order and must
    still return in ``feature_position`` order on load."""
    explanation_id = uuid4()
    feature_contributions = [
        FeatureContribution(
            feature_contribution_id=uuid4(),
            explanation_id=explanation_id,
            feature_position=position,
            feature_name=f"feature_{position}",
            feature_set_version="v1",
            raw_value=float(position),
            preprocessed_value=float(position),
            coefficient=0.1,
            contribution=0.1 * position,
        )
        for position in (2, 0, 1)
    ]
    packet, _empty_features, _rules = _logistic_aggregate(explanation_id=explanation_id)
    checksum = recompute_explanation_checksum(packet, feature_contributions, [])
    packet = packet.model_copy(update={"checksum": checksum})

    await retrieval_bundle.explanations.add(packet, feature_contributions, [])
    _loaded_packet, loaded_features, _loaded_rules = await retrieval_bundle.explanations.get(
        explanation_id
    )
    assert [value.feature_position for value in loaded_features] == [0, 1, 2]
