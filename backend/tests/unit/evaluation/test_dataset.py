from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.evaluation.dataset import build_dataset_snapshot, compute_dataset_checksum
from app.evaluation.splitting import SplitConfig, SplitName, split_dataset
from app.features.extraction import FeatureVector, extract_features
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION
from app.labeling.labels import LabelResult, compute_label
from app.schemas.enums import EvidenceReliability
from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import generate_dataset

SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)


def test_build_dataset_snapshot_is_deterministic_for_identical_arguments() -> None:
    dataset_id = uuid4()
    kwargs: dict[str, Any] = {
        "dataset_id": dataset_id,
        "seed": 11,
        "scenario_count": 40,
        "feature_set": DEFAULT_FEATURE_SET,
        "label_definition": DEFAULT_LABEL_DEFINITION,
        "split_config": SplitConfig(),
        "created_at": SAMPLE_TIME,
    }
    first, _warnings1 = build_dataset_snapshot(**kwargs)
    second, _warnings2 = build_dataset_snapshot(**kwargs)
    assert first.checksum == second.checksum


def test_build_dataset_snapshot_different_seed_produces_different_checksum() -> None:
    dataset_id = uuid4()
    first, _warnings1 = build_dataset_snapshot(
        dataset_id=dataset_id,
        seed=1,
        scenario_count=40,
        feature_set=DEFAULT_FEATURE_SET,
        label_definition=DEFAULT_LABEL_DEFINITION,
        split_config=SplitConfig(),
        created_at=SAMPLE_TIME,
    )
    second, _warnings2 = build_dataset_snapshot(
        dataset_id=dataset_id,
        seed=2,
        scenario_count=40,
        feature_set=DEFAULT_FEATURE_SET,
        label_definition=DEFAULT_LABEL_DEFINITION,
        split_config=SplitConfig(),
        created_at=SAMPLE_TIME,
    )
    assert first.checksum != second.checksum


def _snapshot_inputs(
    seed: int, count: int
) -> tuple[
    list[Scenario], dict[UUID, FeatureVector], dict[UUID, LabelResult], dict[UUID, SplitName]
]:
    scenarios = generate_dataset(seed, count)
    features: dict[UUID, FeatureVector] = {
        s.scenario_id: extract_features(s, DEFAULT_FEATURE_SET) for s in scenarios
    }
    labels: dict[UUID, LabelResult] = {
        s.scenario_id: compute_label(s, DEFAULT_LABEL_DEFINITION) for s in scenarios
    }
    split_assignments, _warnings = split_dataset(scenarios, DEFAULT_LABEL_DEFINITION, SplitConfig())
    return scenarios, features, labels, split_assignments


def test_checksum_changes_when_evidence_reliability_changes() -> None:
    scenarios, features, labels, split_assignments = _snapshot_inputs(seed=5, count=10)
    baseline_checksum = compute_dataset_checksum(scenarios, features, labels, split_assignments)

    target = scenarios[0]
    original_item = target.evidence_items[0]
    new_reliability = (
        EvidenceReliability.LOW
        if original_item.reliability != EvidenceReliability.LOW
        else EvidenceReliability.HIGH
    )
    mutated_item = original_item.model_copy(update={"reliability": new_reliability})
    mutated_scenario = target.model_copy(
        update={"evidence_items": [mutated_item, *target.evidence_items[1:]]}
    )
    mutated_scenarios = [mutated_scenario, *scenarios[1:]]
    mutated_features = dict(features)
    mutated_features[mutated_scenario.scenario_id] = extract_features(
        mutated_scenario, DEFAULT_FEATURE_SET
    )

    mutated_checksum = compute_dataset_checksum(
        mutated_scenarios, mutated_features, labels, split_assignments
    )
    assert mutated_checksum != baseline_checksum


def test_checksum_unaffected_by_title_mutation() -> None:
    scenarios, features, labels, split_assignments = _snapshot_inputs(seed=6, count=10)
    baseline_checksum = compute_dataset_checksum(scenarios, features, labels, split_assignments)

    mutated_scenario = scenarios[0].model_copy(
        update={"title": "A Completely Different Fixture Title"}
    )
    mutated_scenarios = [mutated_scenario, *scenarios[1:]]

    mutated_checksum = compute_dataset_checksum(
        mutated_scenarios, features, labels, split_assignments
    )
    assert mutated_checksum == baseline_checksum
