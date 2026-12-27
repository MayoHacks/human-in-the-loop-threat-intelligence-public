"""Test-only builders for evaluation unit tests.

``make_scenario`` mirrors ``tests.unit.features.factories`` /
``tests.unit.labeling.factories``: built from the real synthetic generator
so ``Scenario``'s referential-integrity validator is always satisfied,
never hand-assembled.

The remaining helpers build minimal, valid instances of this module's own
evaluation types (``FeatureVector``, ``PredictorInput``, ``EvaluationCase``,
``PredictionResult``, ``DatasetManifest``) for tests that only need a
label-blind case/prediction pair (e.g. the metrics worked example) and do
not need a full generated ``Scenario``.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.evaluation.cases import EvaluationCase
from app.evaluation.dataset import DISCLOSURE_TEXT, DatasetManifest, build_dataset_snapshot
from app.evaluation.predictor import PredictionOutcome, PredictionResult, PredictorInput
from app.evaluation.splitting import SplitConfig
from app.features.extraction import FeatureVector, extract_features
from app.features.feature_set import DEFAULT_FEATURE_SET, FeatureSetDefinition
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition, SeverityClass
from app.labeling.labels import LabelResult
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import ProvenanceOrigin
from app.schemas.provenance import GenerationMetadata, Provenance
from app.schemas.records import ObservedEvent
from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import (
    GENERATOR_NAME,
    GENERATOR_VERSION,
    generate_dataset,
)
from tests.unit.schemas.factories import make_observed_event

SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)


def make_scenario(*, seed: int = 1, index: int = 0, **overrides: Any) -> Scenario:
    scenario = generate_dataset(seed, index + 1)[index]
    if overrides:
        scenario = scenario.model_copy(update=overrides)
    return scenario


def resolve_entities(
    event: ObservedEvent, entities: list[SyntheticEntity]
) -> list[SyntheticEntity]:
    """Same filter-and-order-preserving resolution used throughout the app
    (``app.features.extraction._resolve_entities`` and friends),
    reimplemented locally for tests rather than importing a private helper.
    """
    by_id = {entity.entity_id: entity for entity in entities}
    return [by_id[entity_id] for entity_id in event.entity_ids if entity_id in by_id]


def make_predictor_input_from_scenario(
    scenario: Scenario, feature_set: FeatureSetDefinition = DEFAULT_FEATURE_SET
) -> PredictorInput:
    """Builds a real, label-blind ``PredictorInput`` from a generated
    ``Scenario`` -- for tests that need genuinely coherent event/evidence/
    entity/feature data (e.g. baseline-adapter tests)."""
    event = scenario.observed_events[0]
    resolved_entities = resolve_entities(event, scenario.entities)
    features = extract_features(scenario, feature_set)
    return PredictorInput(
        scenario_id=scenario.scenario_id,
        generated_at=scenario.generated_at,
        event=event,
        evidence=scenario.evidence_items,
        entities=resolved_entities,
        features=features,
    )


def make_feature_vector(*, scenario_id: UUID | None = None, **overrides: Any) -> FeatureVector:
    defaults: dict[str, Any] = {
        "scenario_id": scenario_id if scenario_id is not None else uuid4(),
        "feature_set_version": DEFAULT_FEATURE_SET.version,
        "values": dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, 0.0),
        "missingness": dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, False),
        "source_assessment_id": uuid4(),
        "source_model_version": "test-model-1",
    }
    defaults.update(overrides)
    return FeatureVector(**defaults)


def make_predictor_input(*, scenario_id: UUID | None = None, **overrides: Any) -> PredictorInput:
    """Builds a minimal, schema-valid ``PredictorInput`` with an empty
    evidence/entity list -- sufficient for tests (e.g. metrics fixtures)
    that only care about the case/prediction pairing, not realistic
    domain content."""
    sid = scenario_id if scenario_id is not None else uuid4()
    defaults: dict[str, Any] = {
        "scenario_id": sid,
        "generated_at": SAMPLE_TIME,
        "event": make_observed_event(),
        "evidence": [],
        "entities": [],
        "features": make_feature_vector(scenario_id=sid),
    }
    defaults.update(overrides)
    return PredictorInput(**defaults)


def make_label_result(*, scenario_id: UUID | None = None, **overrides: Any) -> LabelResult:
    defaults: dict[str, Any] = {
        "scenario_id": scenario_id if scenario_id is not None else uuid4(),
        "label_definition_version": DEFAULT_LABEL_DEFINITION.version,
        "is_positive": True,
        "severity": SeverityClass.HIGH,
        "is_ambiguous": False,
        "excluded": False,
    }
    defaults.update(overrides)
    return LabelResult(**defaults)


def make_evaluation_case(
    *,
    scenario_id: UUID | None = None,
    input_overrides: dict[str, Any] | None = None,
    label_overrides: dict[str, Any] | None = None,
) -> EvaluationCase:
    sid = scenario_id if scenario_id is not None else uuid4()
    predictor_input = make_predictor_input(scenario_id=sid, **(input_overrides or {}))
    label = make_label_result(scenario_id=sid, **(label_overrides or {}))
    return EvaluationCase(input=predictor_input, label=label)


def make_prediction_result(
    *, scenario_id: UUID | None = None, **overrides: Any
) -> PredictionResult:
    defaults: dict[str, Any] = {
        "scenario_id": scenario_id if scenario_id is not None else uuid4(),
        "predictor_name": "test-predictor",
        "predictor_version": "test-1",
        "score": 0.5,
        "outcome": PredictionOutcome.POSITIVE,
        "tier": None,
        "rationale": None,
    }
    defaults.update(overrides)
    return PredictionResult(**defaults)


def make_manifest(
    *,
    seed: int = 1,
    scenario_count: int = 200,
    dataset_id: UUID | None = None,
    created_at: datetime = SAMPLE_TIME,
    feature_set: FeatureSetDefinition = DEFAULT_FEATURE_SET,
    label_definition: LabelDefinition = DEFAULT_LABEL_DEFINITION,
    split_config: SplitConfig | None = None,
) -> DatasetManifest:
    """Builds a real, checksum-valid ``DatasetManifest`` via
    ``build_dataset_snapshot`` -- for tests that need a manifest that
    genuinely round-trips against the generator (e.g. benchmark-runner
    happy-path and tampering tests)."""
    manifest, _warnings = build_dataset_snapshot(
        dataset_id=dataset_id if dataset_id is not None else uuid4(),
        seed=seed,
        scenario_count=scenario_count,
        feature_set=feature_set,
        label_definition=label_definition,
        split_config=split_config if split_config is not None else SplitConfig(),
        created_at=created_at,
    )
    return manifest


def make_empty_manifest(**overrides: Any) -> DatasetManifest:
    """Builds a ``DatasetManifest`` by hand with ``scenario_count=0`` --
    deliberately not via ``build_dataset_snapshot``, which would already
    reject an empty dataset earlier (inside ``split_dataset``) before a
    manifest could ever be built. Used only to exercise
    ``BenchmarkRunner.run``'s own separate empty-dataset guard."""
    provenance = Provenance(
        source_system=GENERATOR_NAME,
        source_id="empty-manifest-fixture",
        retrieved_or_ingested_at=SAMPLE_TIME,
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadata(
            generator_name=GENERATOR_NAME,
            generator_version=GENERATOR_VERSION,
            seed=1,
            generated_at=SAMPLE_TIME,
        ),
    )
    defaults: dict[str, Any] = {
        "dataset_id": uuid4(),
        "schema_version": "evaluation-dataset-v1",
        "generator_name": GENERATOR_NAME,
        "generator_version": GENERATOR_VERSION,
        "seed": 1,
        "scenario_count": 0,
        "scenario_ids": [],
        "feature_set_version": DEFAULT_FEATURE_SET.version,
        "label_definition_version": DEFAULT_LABEL_DEFINITION.version,
        "created_at": SAMPLE_TIME,
        "row_count": 0,
        "class_counts": {"positive": 0, "negative": 0},
        "split_assignments": {},
        "split_config": SplitConfig(),
        "exclusion_rules": [],
        "checksum": "deliberately-irrelevant-checksum",
        "provenance": provenance,
        "disclosure": DISCLOSURE_TEXT,
    }
    defaults.update(overrides)
    return DatasetManifest(**defaults)
