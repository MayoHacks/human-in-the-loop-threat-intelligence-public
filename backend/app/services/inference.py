"""Bounded, trusted-model, synthetic-only inference (ADR-0012 Section T;
Task #7).

``RunTrustedModelInference`` is the only way this codebase scores a single
scenario through an approved trained model. It accepts only a
``model_id``, a previously registered dataset snapshot id, and a
``scenario_id`` within that snapshot -- never a raw feature dictionary, an
artifact path, or an algorithm choice. It performs no lifecycle
transition, no assessment mutation, and no external action of any kind;
it is a pure, bounded, read-and-score operation.

**Dataset regeneration, not live ingestion.** Exactly like
``app.evaluation.benchmark.BenchmarkRunner`` and
``app.services.training.StartTrainingRun``, the scenario scored here is
reconstructed by regenerating ``generate_dataset(manifest.seed,
manifest.scenario_count)`` and checksum-verifying it against the stored
``DatasetManifest`` -- never read from a live, independently-ingested
Phase 3A ``ObservedEvent``. This reuses the exact same feature-extraction
path (``extract_features``) that produced the training/evaluation
features for this project's models, so inference-time features are
guaranteed consistent with what the model was fit on. See
``docs/model-governance.md`` for the architectural reasoning
(``observed_event_id`` cannot be reconstructed into the ``Scenario``
``extract_features`` requires, since Phase 3A never ingests
``SourceRecord``s).

**HOLDOUT is unconditionally refused.** No holdout-authorization
mechanism (``model_holdout_authorizations``) exists in this codebase yet
(Task #5/#8/#9 scope). Every scenario assigned to ``SplitName.HOLDOUT`` is
refused for inference until that later, separately approved capability
exists -- a strictly fail-closed posture, not a relaxed one.

**Status gating.** Only ``ModelLifecycleState
.APPROVED_FOR_SYNTHETIC_EVALUATION`` models may be scored. The lifecycle
projection is checked directly, *before* the (potentially more expensive)
artifact load, so an unapproved/retired/rejected model is rejected first
and cheaply -- matching the required external error-priority order
(model not found -> not approved -> artifact issues -> feature-schema
issues -> scenario not found -> abstention).
"""

from dataclasses import dataclass
from uuid import UUID

from app.clock import Clock
from app.evaluation.dataset import compute_dataset_checksum
from app.evaluation.predictor import PredictionOutcome, PredictorInput
from app.evaluation.splitting import SplitName, split_dataset
from app.features.extraction import extract_features
from app.features.registry import resolve_feature_set
from app.labeling.labels import compute_label
from app.labeling.registry import resolve_label_definition
from app.repositories.evaluation_interfaces import DatasetManifestRepository
from app.repositories.training_interfaces import ModelManifestRepository
from app.repositories.training_records import ModelLifecycleState, ModelManifestRecord
from app.schemas.entities import SyntheticEntity
from app.schemas.records import ObservedEvent
from app.schemas.validators import UtcDatetime
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training_commands import RunTrustedModelInferenceCommand
from app.services.training_errors import (
    DatasetSnapshotIntegrityError,
    HoldoutAccessNotAuthorizedError,
    InferenceFeatureSetMismatchError,
    ModelNotApprovedError,
    ScenarioNotInSnapshotError,
)
from synthetic_data.generators.scenario_generator import GENERATOR_VERSION, generate_dataset

_INFERENCE_DISCLOSURE_TEXT = (
    "Synthetic benchmark environment only. This prediction was produced by scoring a "
    "synthetic dataset-snapshot scenario through a trained model; it does not establish "
    "real-world or military predictive validity and authorizes no operational or "
    "autonomous action. See ADR-0012."
)


@dataclass(frozen=True)
class TrustedInferenceResult:
    """The full, self-contained result of one trusted-inference call."""

    model_id: UUID
    training_run_id: UUID
    model_version: str
    decision_policy_version: str
    feature_set_version: str
    label_definition_version: str
    dataset_snapshot_id: UUID
    scenario_id: UUID
    predicted_outcome: PredictionOutcome
    probability: float | None
    abstained: bool
    abstention_rationale: str | None
    computed_at: UtcDatetime
    disclosure: str
    """Always non-empty: set only from the fixed
    ``_INFERENCE_DISCLOSURE_TEXT`` constant, never caller input."""


def _resolve_entities(
    event: ObservedEvent, entities: list[SyntheticEntity]
) -> list[SyntheticEntity]:
    """Same filter-and-order-preserving logic as
    ``app.features.extraction._resolve_entities`` /
    ``app.evaluation.benchmark._resolve_entities``, reimplemented here
    rather than importing either module's private helper."""
    by_id = {entity.entity_id: entity for entity in entities}
    return [by_id[entity_id] for entity_id in event.entity_ids if entity_id in by_id]


async def _resolve_verified_predictor_input(
    dataset_manifests: DatasetManifestRepository,
    manifest: ModelManifestRecord,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
) -> PredictorInput:
    """The shared, security-sensitive scenario-resolution block (ADR-0013,
    Task 5A-4A, plan section H's Blocker-2 resolution): regenerate
    ``generate_dataset(...)``, recompute and verify the dataset-manifest
    checksum, resolve the requested scenario, refuse ``HOLDOUT``, verify
    ``feature_set_version``/``label_definition_version`` agreement, and
    build a ``PredictorInput``.

    Extracted out of ``RunTrustedModelInference.execute()`` verbatim (a pure
    internal refactor -- external behavior byte-for-byte unchanged, proven
    by re-running the existing ``test_inference_service.py``/
    ``test_model_inference_endpoint.py`` suite unmodified) so both
    ``RunTrustedModelInference`` and the new ``ExplainTrustedPrediction``
    call one shared implementation of the holdout-refusal/checksum-
    verification logic, rather than maintaining two independent copies of
    security-sensitive duplication.
    """
    dataset_manifest = await dataset_manifests.get(dataset_snapshot_id)

    scenarios = generate_dataset(dataset_manifest.seed, dataset_manifest.scenario_count)
    feature_set = resolve_feature_set(dataset_manifest.feature_set_version)
    label_definition = resolve_label_definition(dataset_manifest.label_definition_version)

    features_by_id = {s.scenario_id: extract_features(s, feature_set) for s in scenarios}
    labels_by_id = {s.scenario_id: compute_label(s, label_definition) for s in scenarios}
    split_assignments, _split_warnings = split_dataset(
        scenarios, label_definition, dataset_manifest.split_config
    )

    recomputed_checksum = compute_dataset_checksum(
        scenarios, features_by_id, labels_by_id, split_assignments
    )
    if recomputed_checksum != dataset_manifest.checksum:
        if dataset_manifest.generator_version != GENERATOR_VERSION:
            raise DatasetSnapshotIntegrityError(
                f"dataset snapshot {dataset_snapshot_id} checksum mismatch: "
                f"manifest.generator_version={dataset_manifest.generator_version!r} differs "
                f"from the installed GENERATOR_VERSION={GENERATOR_VERSION!r}; regenerate "
                "this snapshot before running inference against it"
            )
        raise DatasetSnapshotIntegrityError(
            f"dataset snapshot {dataset_snapshot_id} checksum mismatch: recomputed "
            f"checksum does not match the stored manifest checksum even though "
            f"generator_version matches ({dataset_manifest.generator_version!r}); this "
            "suggests the manifest was tampered with or corrupted"
        )

    scenario_by_id = {s.scenario_id: s for s in scenarios}
    if scenario_id not in scenario_by_id:
        raise ScenarioNotInSnapshotError(
            f"scenario {scenario_id} does not belong to dataset snapshot {dataset_snapshot_id}"
        )

    if split_assignments[scenario_id] == SplitName.HOLDOUT:
        raise HoldoutAccessNotAuthorizedError(
            f"scenario {scenario_id} belongs to the HOLDOUT split; holdout access "
            "is not authorized (no holdout-authorization mechanism exists in this codebase)"
        )

    if manifest.feature_set_version != dataset_manifest.feature_set_version:
        raise InferenceFeatureSetMismatchError(
            f"model trained under feature_set_version="
            f"{manifest.feature_set_version!r}, which does not match dataset snapshot "
            f"{dataset_snapshot_id}'s feature_set_version="
            f"{dataset_manifest.feature_set_version!r}"
        )
    if manifest.label_definition_version != dataset_manifest.label_definition_version:
        raise InferenceFeatureSetMismatchError(
            f"model trained under label_definition_version="
            f"{manifest.label_definition_version!r}, which does not match dataset snapshot "
            f"{dataset_snapshot_id}'s label_definition_version="
            f"{dataset_manifest.label_definition_version!r}"
        )

    scenario = scenario_by_id[scenario_id]
    event = scenario.observed_events[0]
    resolved_entities = _resolve_entities(event, scenario.entities)
    return PredictorInput(
        scenario_id=scenario.scenario_id,
        generated_at=scenario.generated_at,
        event=event,
        evidence=scenario.evidence_items,
        entities=resolved_entities,
        features=features_by_id[scenario_id],
    )


class RunTrustedModelInference:
    """Scores one dataset-snapshot scenario through one approved, trusted
    model. See the module docstring for the full required sequence."""

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        model_manifests: ModelManifestRepository,
        artifact_loader: TrustedArtifactLoader,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._model_manifests = model_manifests
        self._artifact_loader = artifact_loader
        self._clock = clock

    async def execute(
        self, command: RunTrustedModelInferenceCommand
    ) -> TrustedInferenceResult:
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION:
            raise ModelNotApprovedError(
                f"model {command.model_id} must be APPROVED_FOR_SYNTHETIC_EVALUATION to serve "
                f"inference, currently {projection.current_status}"
            )

        loaded = await self._artifact_loader.load(command.model_id)
        manifest = loaded.manifest

        # Shared, security-sensitive scenario-resolution block (ADR-0013,
        # Task 5A-4A, plan section H's Blocker-2 resolution) -- see
        # _resolve_verified_predictor_input's own docstring. Pure internal
        # extraction: external behavior byte-for-byte unchanged.
        predictor_input = await _resolve_verified_predictor_input(
            self._dataset_manifests, manifest, command.dataset_snapshot_id, command.scenario_id
        )
        prediction = loaded.predictor.predict(predictor_input)

        return TrustedInferenceResult(
            model_id=manifest.model_id,
            training_run_id=manifest.training_run_id,
            model_version=manifest.algorithm_version,
            decision_policy_version=manifest.decision_policy_version,
            feature_set_version=manifest.feature_set_version,
            label_definition_version=manifest.label_definition_version,
            dataset_snapshot_id=command.dataset_snapshot_id,
            scenario_id=command.scenario_id,
            predicted_outcome=prediction.outcome,
            probability=prediction.score,
            abstained=prediction.outcome == PredictionOutcome.ABSTAIN,
            abstention_rationale=prediction.rationale,
            computed_at=self._clock.now(),
            disclosure=_INFERENCE_DISCLOSURE_TEXT,
        )
