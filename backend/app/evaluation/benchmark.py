"""Pure benchmark orchestration: builds cases, runs a ``Predictor``, and
computes metrics over a reproducible dataset snapshot (ADR-0011).

``BenchmarkRunner`` deliberately has ZERO repository/database dependency.
Persistence of a ``BenchmarkRunResult`` is a later task's application-service
responsibility, mirroring how ``app.orchestration.pipeline.create_assessment``
stays pure while ``app.services.assessments`` does all the persisting --
``BenchmarkRunner.run`` never opens a session, never reads or writes a table,
and never imports anything from ``app.db`` or ``app.services``.

``run`` regenerates its dataset via a HARD-CODED call to
``generate_dataset(manifest.seed, manifest.scenario_count)``. This is
deliberately NOT an injectable parameter, per ADR-0011: an injectable
scenario source would be an unguarded seam that could later be pointed at
real/ingested data without ever triggering the ``docs/safety-and-scope.md``
real-dataset ADR gate. The only way to change what data a benchmark run
scores against is to change the manifest's ``(seed, scenario_count)`` and
regenerate a new checksummed manifest through
``app.evaluation.dataset.build_dataset_snapshot`` -- never by handing this
runner a different scenario source directly.

A checksum mismatch between a manifest and its regenerated contents is a
hard precondition failure, not a "failed" ``BenchmarkRunResult`` -- it is
raised as an exception before a run ever starts (see
``DatasetChecksumMismatchError`` / ``DatasetGeneratorVersionMismatchError``
below), so a caller can never mistake a corrupted/stale manifest for a
completed-but-poor-scoring run. The only condition that produces a
``status="failed"`` result (rather than an exception) is a predictor
reporting an inconsistent ``predictor_name``/``predictor_version`` across
its own predictions for one run -- see ``BenchmarkRunner.run``'s docstring.
"""

import importlib.metadata
import sys
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.evaluation.cases import EvaluationCase
from app.evaluation.dataset import DISCLOSURE_TEXT, DatasetManifest, compute_dataset_checksum
from app.evaluation.metrics import (
    MetricsConfig,
    MetricsReport,
    compute_metrics,
    compute_subgroup_metrics,
)
from app.evaluation.predictor import PredictionResult, Predictor, PredictorInput
from app.evaluation.splitting import SplitName, split_dataset
from app.evaluation.warnings import EvaluationWarning
from app.features.extraction import FeatureVector, extract_features
from app.features.registry import resolve_feature_set
from app.labeling.labels import LabelResult, compute_label
from app.labeling.registry import resolve_label_definition
from app.schemas.entities import SyntheticEntity
from app.schemas.records import ObservedEvent
from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import GENERATOR_VERSION, generate_dataset

_ENVIRONMENT_PACKAGES = ("fastapi", "pydantic", "sqlalchemy", "asyncpg", "alembic")

_PROPORTIONED_SPLITS = (SplitName.TRAIN, SplitName.VALIDATION, SplitName.TEST, SplitName.HOLDOUT)


class DatasetChecksumMismatchError(Exception):
    """Raised when a manifest's checksum does not match its regenerated contents."""


class DatasetGeneratorVersionMismatchError(DatasetChecksumMismatchError):
    """A distinct, clearer subclass raised when the mismatch is fully explained by
    ``manifest.generator_version`` differing from the installed ``GENERATOR_VERSION``
    -- an expected-to-eventually-happen case (the generator was upgraded since this
    manifest was built), as opposed to an unexplained mismatch (possible
    tampering/corruption), which raises the base ``DatasetChecksumMismatchError``
    instead.
    """


class BenchmarkRunResult(BaseModel):
    """The full, self-contained record of one benchmark run.

    ``test_metrics`` is the PRIMARY reported result -- computed over the TEST
    split ONLY (standard practice: never report train/holdout performance as
    "the" benchmark number). ``metrics_by_split`` additionally reports one
    entry per ``SplitName`` that has at least one case, for transparency and
    debugging. ``predictions`` covers every scenario in the manifest, across
    every split (including excluded), for full lineage. ``scenario_splits``
    exposes the exact per-scenario split assignment this run computed (the
    same mapping used to build ``metrics_by_split``/``test_metrics``), so a
    persistence layer can record which split each stored prediction belongs
    to without recomputing ``split_dataset`` a second time. ``scenario_labels``
    similarly exposes the exact ``LabelResult`` computed for each scenario
    (the same ``labels_by_id`` mapping this run already built internally to
    compute the test-split metrics), so a persistence layer can record each
    stored prediction's ground-truth label without recomputing
    ``compute_label`` a second time.
    """

    model_config = ConfigDict(frozen=True)

    status: Literal["completed", "failed"]
    dataset_id: UUID
    predictor_name: str
    predictor_version: str
    metrics_config: MetricsConfig
    test_metrics: MetricsReport
    metrics_by_split: dict[str, MetricsReport]
    subgroup_by_category: dict[str, MetricsReport]
    subgroup_by_severity: dict[str, MetricsReport]
    predictions: list[PredictionResult]
    scenario_splits: dict[UUID, SplitName]
    scenario_labels: dict[UUID, LabelResult]
    warnings: list[EvaluationWarning]
    environment: dict[str, str]
    computed_at: datetime
    config_manifest: dict[str, object]
    disclosure: str = Field(min_length=1)


def _resolve_entities(
    event: ObservedEvent, entities: list[SyntheticEntity]
) -> list[SyntheticEntity]:
    """Same filter-and-order-preserving logic as
    ``app.features.extraction._resolve_entities`` /
    ``app.scoring.rules._resolve_entities``, reimplemented here rather than
    importing either module's private helper.
    """
    by_id = {entity.entity_id: entity for entity in entities}
    return [by_id[entity_id] for entity_id in event.entity_ids if entity_id in by_id]


def _build_case(
    scenario: Scenario, feature_vector: FeatureVector, label: LabelResult
) -> EvaluationCase:
    event = scenario.observed_events[0]
    resolved_entities = _resolve_entities(event, scenario.entities)
    predictor_input = PredictorInput(
        scenario_id=scenario.scenario_id,
        generated_at=scenario.generated_at,
        event=event,
        evidence=scenario.evidence_items,
        entities=resolved_entities,
        features=feature_vector,
    )
    return EvaluationCase(input=predictor_input, label=label)


def _check_predictor_consistency(predictions: list[PredictionResult]) -> EvaluationWarning | None:
    """Verifies every ``PredictionResult`` reports the same ``predictor_name``
    and ``predictor_version`` as the first one. Returns ``None`` when
    consistent (or when ``predictions`` is empty), otherwise one
    ``EvaluationWarning`` naming the expected identity and every
    ``scenario_id`` that reported a different one.
    """
    if not predictions:
        return None
    first = predictions[0]
    inconsistent_ids = sorted(
        str(prediction.scenario_id)
        for prediction in predictions
        if prediction.predictor_name != first.predictor_name
        or prediction.predictor_version != first.predictor_version
    )
    if not inconsistent_ids:
        return None
    return EvaluationWarning(
        code="predictor_version_inconsistent",
        message=(
            f"predictor reported inconsistent identity across predictions: expected "
            f"predictor_name={first.predictor_name!r}, predictor_version="
            f"{first.predictor_version!r} (from the first prediction), but "
            f"{len(inconsistent_ids)} prediction(s) reported a different identity "
            f"(scenario_ids: {inconsistent_ids})"
        ),
    )


def _capture_environment() -> dict[str, str]:
    """Captures the running Python version and the installed version of each
    of this project's dependencies. A package that cannot be resolved (e.g.
    not installed in a stripped-down environment) is simply omitted rather
    than failing the whole run.
    """
    environment: dict[str, str] = {"python_version": sys.version}
    for package in _ENVIRONMENT_PACKAGES:
        try:
            environment[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue
    return environment


class BenchmarkRunner:
    """Pure evaluation orchestration (ADR-0011): builds cases, calls the
    given ``Predictor``, computes metrics. See the module docstring for why
    this class has no repository/database dependency and why its dataset
    regeneration call is hard-coded rather than injectable.
    """

    def run(
        self,
        manifest: DatasetManifest,
        predictor: Predictor,
        *,
        metrics_config: MetricsConfig,
        computed_at: datetime,
    ) -> BenchmarkRunResult:
        """Regenerates ``manifest``'s dataset, checksum-verifies it, scores
        every scenario through ``predictor``, and computes the full set of
        metrics.

        Raises ``DatasetGeneratorVersionMismatchError`` or
        ``DatasetChecksumMismatchError`` (uncaught) before a run ever starts
        if the regenerated dataset's checksum does not match
        ``manifest.checksum``. Raises ``UnknownFeatureSetVersionError`` /
        ``UnknownLabelDefinitionVersionError`` (uncaught) if the manifest
        names an unregistered feature-set or label-definition version. Lets
        any exception from ``predictor.predict`` propagate uncaught -- a
        predictor bug is not this runner's job to hide.

        The returned ``BenchmarkRunResult.status`` is ``"failed"`` only when
        ``predictor`` reports an inconsistent ``predictor_name`` /
        ``predictor_version`` across its own predictions for this run (every
        metrics field is still computed, for debugging visibility);
        otherwise it is ``"completed"``.
        """
        scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
        if not scenarios:
            raise ValueError(
                f"cannot run a benchmark against an empty dataset "
                f"(dataset_id={manifest.dataset_id}, scenario_count=0); "
                "a manifest must describe at least one scenario"
            )

        feature_set = resolve_feature_set(manifest.feature_set_version)
        label_definition = resolve_label_definition(manifest.label_definition_version)

        features_by_id: dict[UUID, FeatureVector] = {
            scenario.scenario_id: extract_features(scenario, feature_set)
            for scenario in scenarios
        }
        labels_by_id: dict[UUID, LabelResult] = {
            scenario.scenario_id: compute_label(scenario, label_definition)
            for scenario in scenarios
        }
        split_assignments, split_warnings = split_dataset(
            scenarios, label_definition, manifest.split_config
        )

        recomputed_checksum = compute_dataset_checksum(
            scenarios, features_by_id, labels_by_id, split_assignments
        )
        if recomputed_checksum != manifest.checksum:
            if manifest.generator_version != GENERATOR_VERSION:
                raise DatasetGeneratorVersionMismatchError(
                    f"dataset checksum mismatch for dataset_id={manifest.dataset_id}: "
                    f"manifest.generator_version={manifest.generator_version!r} differs "
                    f"from the installed GENERATOR_VERSION={GENERATOR_VERSION!r}; "
                    "regenerate this manifest against the currently installed generator "
                    "before running a benchmark against it"
                )
            raise DatasetChecksumMismatchError(
                f"dataset checksum mismatch for dataset_id={manifest.dataset_id}: "
                f"recomputed checksum {recomputed_checksum!r} does not match manifest "
                f"checksum {manifest.checksum!r}, even though generator_version matches "
                f"({manifest.generator_version!r}); this suggests the manifest was "
                "tampered with or corrupted"
            )

        cases = [
            _build_case(
                scenario, features_by_id[scenario.scenario_id], labels_by_id[scenario.scenario_id]
            )
            for scenario in scenarios
        ]

        predictions = [predictor.predict(case.input) for case in cases]
        predictions_by_id: dict[UUID, PredictionResult] = {
            prediction.scenario_id: prediction for prediction in predictions
        }

        inconsistency_warning = _check_predictor_consistency(predictions)
        status: Literal["completed", "failed"] = (
            "failed" if inconsistency_warning is not None else "completed"
        )
        first_prediction = predictions[0]

        cases_by_split: dict[SplitName, list[EvaluationCase]] = {}
        for case in cases:
            split = split_assignments[case.input.scenario_id]
            cases_by_split.setdefault(split, []).append(case)

        metrics_by_split: dict[str, MetricsReport] = {}
        for split_name in _PROPORTIONED_SPLITS:
            split_cases = cases_by_split.get(split_name, [])
            if not split_cases:
                continue
            split_predictions = [predictions_by_id[case.input.scenario_id] for case in split_cases]
            metrics_by_split[split_name.value] = compute_metrics(
                split_cases, split_predictions, metrics_config
            )

        test_cases = cases_by_split.get(SplitName.TEST, [])
        test_predictions = [predictions_by_id[case.input.scenario_id] for case in test_cases]
        test_metrics = compute_metrics(test_cases, test_predictions, metrics_config)

        subgroup_by_category = compute_subgroup_metrics(
            test_cases,
            test_predictions,
            metrics_config,
            key_fn=lambda case: case.input.event.category.value,
        )
        subgroup_by_severity = compute_subgroup_metrics(
            test_cases,
            test_predictions,
            metrics_config,
            key_fn=lambda case: case.label.severity.value,
        )

        warnings = list(split_warnings)
        if inconsistency_warning is not None:
            warnings.append(inconsistency_warning)

        return BenchmarkRunResult(
            status=status,
            dataset_id=manifest.dataset_id,
            predictor_name=first_prediction.predictor_name,
            predictor_version=first_prediction.predictor_version,
            metrics_config=metrics_config,
            test_metrics=test_metrics,
            metrics_by_split=metrics_by_split,
            subgroup_by_category=subgroup_by_category,
            subgroup_by_severity=subgroup_by_severity,
            predictions=predictions,
            scenario_splits=split_assignments,
            scenario_labels=labels_by_id,
            warnings=warnings,
            environment=_capture_environment(),
            computed_at=computed_at,
            config_manifest=metrics_config.model_dump(),
            disclosure=DISCLOSURE_TEXT,
        )
