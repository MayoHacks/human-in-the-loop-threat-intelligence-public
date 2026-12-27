"""Phase 4B training/model-governance use cases (ADR-0012).

Mirrors ``app.services.evaluation``'s pattern exactly: constructor-injected
repository Protocols (plus a ``Clock`` and, where needed, a ``Predictor``),
one ``async def execute(command) -> Result`` per use case, and sequential
(not gathered) repository calls so a caller's ``TrainingPostgresUnitOfWork``
can wrap the sequence transactionally without restructuring it.

**Orchestration boundary.** These services call the already-built pure
functions in ``app.training`` (``fit_preprocessing``, ``select_hyperparameters``,
``fit_calibration``, ``select_threshold``, ``predict_raw_score``,
``build_artifact_payload``/``serialize_artifact_payload``) in sequence; they
never reimplement logistic regression, metrics, or calibration mathematics
themselves. ``BenchmarkRunner`` (Phase 4A, unmodified) is invoked directly
for evaluation, never reimplemented.

**Split-usage boundary, enforced structurally.** ``TRAIN`` scenarios feed
``fit_preprocessing``/``select_hyperparameters`` (as the train half);
``validation_tune`` feeds ``select_hyperparameters`` (as the tune half);
``validation_calibration`` feeds ``fit_calibration``; ``validation_policy``
feeds ``select_threshold``; ``TEST``/``HOLDOUT`` scenarios are never even
extracted into a variable here -- ``StartTrainingRun`` reads only
``SplitName.TRAIN``/``SplitName.VALIDATION`` from ``split_assignments``, and
``EvaluateTrainedModel`` delegates entirely to ``BenchmarkRunner.run``
(which reads ``TEST`` for its primary reported metrics, per ADR-0011,
completely independently of anything this module touches). ``HOLDOUT``
evaluation has no service in this task at all (ADR-0012 Task #5 scope).

**Artifact boundary.** ``StartTrainingRun`` builds the real, canonical
plain-JSON artifact payload (``app.training.artifact``) and writes it
through the injected ``ArtifactStore`` -- but never reads one back.
Trusted-model loading/inference is a later task's responsibility.

This module never calls the bare ``uuid4`` function directly to mint an
id, nor reads the wall clock directly -- ``tests/api/test_determinism_guard.py``
forbids both literal patterns anywhere under ``app.services`` (see
``app.services.evaluation``'s own module docstring for the exact
mechanism this module reuses: ``_new_id()``, one ``default_factory=uuid4``
field per call, and the constructor-injected ``Clock``).
"""

import hashlib
import importlib.metadata
import sys
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.audit.service import record_event
from app.clock import Clock
from app.evaluation.benchmark import (
    BenchmarkRunner,
    BenchmarkRunResult,
    DatasetChecksumMismatchError,
    DatasetGeneratorVersionMismatchError,
)
from app.evaluation.dataset import DatasetManifest, compute_dataset_checksum
from app.evaluation.metrics import MetricsConfig
from app.evaluation.predictor import Predictor
from app.evaluation.splitting import SplitName, split_dataset
from app.evaluation.warnings import EvaluationWarning
from app.features.extraction import extract_features
from app.features.registry import resolve_feature_set
from app.labeling.labels import compute_label
from app.labeling.registry import resolve_label_definition
from app.repositories.artifact_store import ArtifactStore
from app.repositories.evaluation_interfaces import (
    BenchmarkRunRepository,
    DatasetManifestRepository,
    MetricResultRepository,
    PredictionRepository,
)
from app.repositories.evaluation_records import (
    BenchmarkRunRecord,
    MetricResultRecord,
    PredictionRecord,
)
from app.repositories.interfaces import AuditRepository
from app.repositories.training_interfaces import (
    CalibrationResultRepository,
    HyperparameterTrialRepository,
    ModelArtifactRepository,
    ModelLifecycleEventRepository,
    ModelManifestRepository,
    TrainingRunRepository,
)
from app.repositories.training_records import (
    CalibrationResultRecord,
    HyperparameterTrialRecord,
    ModelArtifactRecord,
    ModelCard,
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)
from app.schemas.audit import AuditEvent
from app.schemas.enums import AuditAction
from app.services.training_commands import (
    EvaluateTrainedModelCommand,
    MarkModelCandidateCommand,
    RejectModelCommand,
    RequestModelApprovalCommand,
    RetireModelCommand,
    StartTrainingRunCommand,
)
from app.services.training_errors import (
    ArtifactVerificationFailedError,
    BenchmarkFailedError,
    IllegalLifecycleTransitionError,
    InsufficientTrainingDataError,
    MissingActorOrRationaleError,
)
from app.training.artifact import (
    ARTIFACT_FORMAT,
    build_artifact_payload,
    build_dependency_metadata,
    serialize_artifact_payload,
)
from app.training.calibration import apply_calibration, fit_calibration
from app.training.contract import ScoredExample
from app.training.hyperparameters import predict_raw_score, select_hyperparameters
from app.training.preprocessing import apply_preprocessing, fit_preprocessing
from app.training.registry import resolve_training_config
from app.training.threshold import select_threshold
from app.training.validation_subsplit import SubsplitName, split_validation_subsets
from synthetic_data.generators.scenario_generator import GENERATOR_VERSION, generate_dataset

_LIFECYCLE_SCHEMA_VERSION = "lifecycle-v1"
_TRAINING_ACTOR = "training-pipeline"
_DISCLOSURE_TEXT = (
    "Synthetic benchmark environment only. This model was trained and calibrated "
    "entirely on synthetic data; reported performance does not establish real-world "
    "or military predictive validity. See ADR-0012."
)
_ENVIRONMENT_PACKAGES = (
    "fastapi",
    "pydantic",
    "sqlalchemy",
    "asyncpg",
    "alembic",
    "scikit-learn",
    "numpy",
)


class _GeneratedId(BaseModel):
    """A single fresh id, produced via a ``default_factory=uuid4`` field --
    see the module docstring for why this indirection exists instead of a
    bare ``uuid4`` call at each use site below."""

    model_config = ConfigDict(frozen=True)

    value: UUID = Field(default_factory=uuid4)


def _new_id() -> UUID:
    return _GeneratedId().value


def _require_actor_and_rationale(actor: str, rationale: str) -> None:
    if not actor.strip() or not rationale.strip():
        raise MissingActorOrRationaleError(
            "actor and rationale are both required and must be non-blank for this lifecycle "
            "transition."
        )


def _capture_environment() -> dict[str, str]:
    """Mirrors ``app.evaluation.benchmark``'s own ``_capture_environment``,
    reimplemented here (not imported -- that one is module-private) with
    ``scikit-learn``/``numpy`` added to the captured package set."""
    environment: dict[str, str] = {"python_version": sys.version}
    for package in _ENVIRONMENT_PACKAGES:
        try:
            environment[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            continue
    return environment


def _capture_artifact_dependency_metadata() -> dict[str, str]:
    """Builds the artifact's allowlisted ``dependency_metadata`` block
    (exactly ``{"python", "numpy", "scikit_learn"}``, ADR-0012 Task #7) --
    a narrower, differently-keyed *view of the exact same capture* as
    ``_capture_environment()``, deliberately reusing its values verbatim
    (never a separately computed Python/package version string) so
    ``TrustedArtifactLoader`` can cross-check the artifact's embedded
    ``dependency_metadata`` against ``TrainingRunRecord.environment``
    byte-for-byte, with no risk of the two divergent capture mechanisms
    ever disagreeing."""
    environment = _capture_environment()
    return build_dependency_metadata(
        python=environment.get("python_version", ""),
        numpy=environment.get("numpy", ""),
        scikit_learn=environment.get("scikit-learn", ""),
    )


class TrainingRunResult:
    """The full, self-contained record of one completed training run --
    everything ``StartTrainingRun`` persisted, so a caller never needs to
    re-query for the pieces it just built. Deliberately a plain class, not
    a Pydantic model or an ORM object: distinct from both (see the module
    docstring's architecture boundary)."""

    def __init__(
        self,
        *,
        training_run: TrainingRunRecord,
        model_manifest: ModelManifestRecord,
        calibration_result: CalibrationResultRecord,
        hyperparameter_trials: list[HyperparameterTrialRecord],
        model_artifact: ModelArtifactRecord,
        warnings: list[EvaluationWarning],
    ) -> None:
        self.training_run = training_run
        self.model_manifest = model_manifest
        self.calibration_result = calibration_result
        self.hyperparameter_trials = hyperparameter_trials
        self.model_artifact = model_artifact
        self.warnings = warnings


class StartTrainingRun:
    """Trains one logistic-regression model from an existing dataset
    snapshot and persists the full result atomically (within whatever
    transaction the caller's ``TrainingPostgresUnitOfWork`` opened).

    Never produces ``APPROVED_FOR_SYNTHETIC_EVALUATION``, ``CANDIDATE``, or
    any status other than ``TRAINED`` -- training alone never approves a
    model (ADR-0012).
    """

    def __init__(
        self,
        dataset_manifests: DatasetManifestRepository,
        training_runs: TrainingRunRepository,
        hyperparameter_trials: HyperparameterTrialRepository,
        calibration_results: CalibrationResultRepository,
        model_manifests: ModelManifestRepository,
        model_artifacts: ModelArtifactRepository,
        artifact_store: ArtifactStore,
        clock: Clock,
    ) -> None:
        self._dataset_manifests = dataset_manifests
        self._training_runs = training_runs
        self._hyperparameter_trials = hyperparameter_trials
        self._calibration_results = calibration_results
        self._model_manifests = model_manifests
        self._model_artifacts = model_artifacts
        self._artifact_store = artifact_store
        self._clock = clock

    async def execute(self, command: StartTrainingRunCommand) -> TrainingRunResult:
        manifest = await self._dataset_manifests.get(command.dataset_id)
        training_config = resolve_training_config(command.training_config_version)

        scenarios = generate_dataset(manifest.seed, manifest.scenario_count)
        feature_set = resolve_feature_set(manifest.feature_set_version)
        label_definition = resolve_label_definition(manifest.label_definition_version)

        features_by_id = {s.scenario_id: extract_features(s, feature_set) for s in scenarios}
        labels_by_id = {s.scenario_id: compute_label(s, label_definition) for s in scenarios}
        split_assignments, split_warnings = split_dataset(
            scenarios, label_definition, manifest.split_config
        )

        recomputed_checksum = compute_dataset_checksum(
            scenarios, features_by_id, labels_by_id, split_assignments
        )
        if recomputed_checksum != manifest.checksum:
            self._raise_checksum_mismatch(manifest)

        train_scenarios = [
            s for s in scenarios if split_assignments[s.scenario_id] is SplitName.TRAIN
        ]
        validation_scenarios = [
            s for s in scenarios if split_assignments[s.scenario_id] is SplitName.VALIDATION
        ]
        if not train_scenarios or not validation_scenarios:
            raise InsufficientTrainingDataError(
                f"dataset {manifest.dataset_id} has {len(train_scenarios)} TRAIN and "
                f"{len(validation_scenarios)} VALIDATION scenario(s); both must be non-empty."
            )

        subsplit_assignments, subsplit_warnings = split_validation_subsets(
            validation_scenarios, label_definition, training_config.validation_subsplit_config
        )
        tune_scenarios = [
            s
            for s in validation_scenarios
            if subsplit_assignments[s.scenario_id] is SubsplitName.VALIDATION_TUNE
        ]
        calibration_scenarios = [
            s
            for s in validation_scenarios
            if subsplit_assignments[s.scenario_id] is SubsplitName.VALIDATION_CALIBRATION
        ]
        policy_scenarios = [
            s
            for s in validation_scenarios
            if subsplit_assignments[s.scenario_id] is SubsplitName.VALIDATION_POLICY
        ]
        if not tune_scenarios or not policy_scenarios:
            raise InsufficientTrainingDataError(
                f"dataset {manifest.dataset_id}'s validation subsplit produced "
                f"{len(tune_scenarios)} validation_tune and {len(policy_scenarios)} "
                "validation_policy scenario(s); both must be non-empty (validation_calibration "
                "may legitimately be small or empty -- fit_calibration falls back cleanly, see "
                "app.training.calibration)."
            )

        train_vectors = [features_by_id[s.scenario_id] for s in train_scenarios]
        preprocessing_spec = fit_preprocessing(train_vectors, feature_set)

        def _scaled(scenario_id: UUID) -> list[float]:
            return apply_preprocessing(preprocessing_spec, features_by_id[scenario_id])

        train_x = [_scaled(s.scenario_id) for s in train_scenarios]
        train_y = [labels_by_id[s.scenario_id].is_positive for s in train_scenarios]
        tune_x = [_scaled(s.scenario_id) for s in tune_scenarios]
        tune_y = [labels_by_id[s.scenario_id].is_positive for s in tune_scenarios]

        selection_result = select_hyperparameters(
            training_config.hyperparameter_grid,
            train_x,
            train_y,
            tune_x,
            tune_y,
            training_config.seed,
        )

        def _raw_score(scenario_id: UUID) -> float:
            scaled = _scaled(scenario_id)
            return predict_raw_score(selection_result.coef, selection_result.intercept, scaled)

        calibration_examples = [
            ScoredExample(
                scenario_id=s.scenario_id,
                score=_raw_score(s.scenario_id),
                is_positive=labels_by_id[s.scenario_id].is_positive,
            )
            for s in calibration_scenarios
        ]
        calibration_report, calibration_params, calibration_warnings = fit_calibration(
            calibration_examples, training_config.calibration_config
        )

        def _calibrated_score(scenario_id: UUID) -> float:
            return apply_calibration(_raw_score(scenario_id), calibration_params)

        policy_examples = [
            ScoredExample(
                scenario_id=s.scenario_id,
                score=_calibrated_score(s.scenario_id),
                is_positive=labels_by_id[s.scenario_id].is_positive,
            )
            for s in policy_scenarios
        ]
        threshold_result = select_threshold(policy_examples, training_config.threshold_config)

        computed_at = self._clock.now()
        training_run_id = _new_id()
        model_id = _new_id()
        artifact_id = _new_id()

        payload_dict = build_artifact_payload(
            model_id=model_id,
            training_run_id=training_run_id,
            algorithm_id=training_config.algorithm_id,
            model_version=training_config.algorithm_version,
            feature_set_version=manifest.feature_set_version,
            label_definition_version=manifest.label_definition_version,
            preprocessing=preprocessing_spec,
            coef=selection_result.coef,
            intercept=selection_result.intercept,
            calibration=calibration_params,
            calibration_bins=calibration_report.calibration_bins_after,
            threshold=threshold_result.threshold,
            threshold_objective=threshold_result.objective,
            abstention_config=training_config.abstention_config,
            dependency_metadata=_capture_artifact_dependency_metadata(),
        )
        payload_bytes = serialize_artifact_payload(payload_dict)
        local_checksum = hashlib.sha256(payload_bytes).hexdigest()

        write_result = await self._artifact_store.write(training_run_id, payload_bytes)
        if write_result.checksum != local_checksum:
            await self._artifact_store.discard(write_result.artifact_key)
            raise ArtifactVerificationFailedError(
                "artifact checksum returned by the artifact store did not match the checksum "
                "computed locally over the same payload; the artifact was discarded."
            )

        training_run_record = TrainingRunRecord(
            training_run_id=training_run_id,
            dataset_manifest_id=manifest.dataset_id,
            feature_set_version=manifest.feature_set_version,
            label_definition_version=manifest.label_definition_version,
            algorithm_id=training_config.algorithm_id.value,
            algorithm_version=training_config.algorithm_version,
            training_config_version=training_config.version,
            training_config=training_config.model_dump(mode="json"),
            seed=training_config.seed,
            validation_subsplit_counts={
                "validation_tune": len(tune_scenarios),
                "validation_calibration": len(calibration_scenarios),
                "validation_policy": len(policy_scenarios),
            },
            preprocessing_spec=preprocessing_spec.model_dump(mode="json"),
            selected_hyperparameters=dict(selection_result.chosen_candidate.values),
            coef=list(selection_result.coef),
            intercept=selection_result.intercept,
            warnings=[*split_warnings, *subsplit_warnings, *calibration_warnings],
            environment=_capture_environment(),
            disclosure=_DISCLOSURE_TEXT,
            created_at=computed_at,
        )

        trial_records = [
            HyperparameterTrialRecord(
                trial_id=_new_id(),
                training_run_id=training_run_id,
                candidate_index=trial.candidate_index,
                hyperparameters=dict(trial.hyperparameters),
                pr_auc=trial.pr_auc,
                pr_auc_undefined_reason=trial.pr_auc_undefined_reason,
                is_selected=trial.candidate_index == selection_result.chosen_index,
                created_at=computed_at,
            )
            for trial in selection_result.trial_results
        ]

        model_card = ModelCard(
            intended_use=(
                "Synthetic decision-support demonstration only; not for real-world deployment."
            ),
            limitations=(
                "Trained and calibrated entirely on synthetic data generated by this project's "
                "own generator; performance reflects recovery of synthetic generator structure, "
                "not real-world predictive validity."
            ),
            synthetic_only_statement=(
                "This model is trained, calibrated, and evaluated exclusively on synthetic data."
            ),
            no_real_world_validity_statement=(
                "Reported performance does not establish real-world or military effectiveness."
            ),
        )

        manifest_record = ModelManifestRecord(
            model_id=model_id,
            training_run_id=training_run_id,
            dataset_manifest_id=manifest.dataset_id,
            dataset_checksum=manifest.checksum,
            feature_set_version=manifest.feature_set_version,
            label_definition_version=manifest.label_definition_version,
            algorithm_id=training_config.algorithm_id.value,
            algorithm_version=training_config.algorithm_version,
            decision_policy_version=f"{training_config.algorithm_version}+threshold-v1",
            hyperparameters=dict(selection_result.chosen_candidate.values),
            calibration_method=calibration_report.method,
            threshold=threshold_result.threshold,
            threshold_objective=threshold_result.objective,
            threshold_candidate_sweep=[
                candidate.model_dump(mode="json") for candidate in threshold_result.candidate_sweep
            ],
            abstention_config=training_config.abstention_config.model_dump(mode="json"),
            artifact_id=artifact_id,
            artifact_format=ARTIFACT_FORMAT,
            artifact_checksum=write_result.checksum,
            evaluation_linkage=None,
            model_card=model_card,
            created_at=computed_at,
            created_by=_TRAINING_ACTOR,
            disclosure=_DISCLOSURE_TEXT,
        )

        calibration_record = CalibrationResultRecord(
            calibration_result_id=_new_id(),
            model_id=model_id,
            method=calibration_report.method,
            sample_count=calibration_report.sample_count,
            positive_count=calibration_report.positive_count,
            negative_count=calibration_report.negative_count,
            scenario_count=calibration_report.scenario_count,
            gate_passed=calibration_report.gate_passed,
            brier_before=calibration_report.brier_before,
            brier_after=calibration_report.brier_after,
            ece_before=calibration_report.ece_before,
            ece_after=calibration_report.ece_after,
            calibration_bins_before=list(calibration_report.calibration_bins_before),
            calibration_bins_after=calibration_report.calibration_bins_after,
            warnings=list(calibration_warnings),
            created_at=computed_at,
        )

        artifact_record = ModelArtifactRecord(
            artifact_id=artifact_id,
            model_id=model_id,
            format=ARTIFACT_FORMAT,
            relative_path=write_result.artifact_key,
            checksum=write_result.checksum,
            size_bytes=write_result.size_bytes,
            created_at=computed_at,
        )

        training_rationale = (
            f"Training run {training_run_id} completed for dataset {manifest.dataset_id}."
        )
        initial_event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=model_id,
            previous_state=None,
            new_state=ModelLifecycleState.TRAINED,
            occurred_at=computed_at,
            actor=_TRAINING_ACTOR,
            actor_type="service",
            rationale=training_rationale,
            state_version=0,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )

        try:
            # Sequential, not gathered -- see class/module docstring on the
            # atomicity boundary (the caller's unit of work covers all of
            # these, or none of them).
            await self._training_runs.add(training_run_record)
            if trial_records:
                await self._hyperparameter_trials.add_many(trial_records)
            await self._model_manifests.add(manifest_record, initial_event=initial_event)
            await self._calibration_results.add(calibration_record)
            await self._model_artifacts.add(artifact_record)
        except Exception:
            # Best-effort compensation for a failure *during this call*.
            # A failure in the caller's surrounding commit (which happens
            # strictly after this method returns) cannot be compensated
            # here -- that is an accepted, documented residual gap; see
            # this module's test suite and the Task #5 report.
            await self._artifact_store.discard(write_result.artifact_key)
            raise

        return TrainingRunResult(
            training_run=training_run_record,
            model_manifest=manifest_record,
            calibration_result=calibration_record,
            hyperparameter_trials=trial_records,
            model_artifact=artifact_record,
            warnings=training_run_record.warnings,
        )

    def _raise_checksum_mismatch(self, manifest: DatasetManifest) -> None:
        if manifest.generator_version != GENERATOR_VERSION:
            raise DatasetGeneratorVersionMismatchError(
                f"dataset checksum mismatch for dataset_id={manifest.dataset_id}: "
                f"manifest.generator_version={manifest.generator_version!r} differs from the "
                f"installed GENERATOR_VERSION={GENERATOR_VERSION!r}; regenerate this manifest "
                "against the currently installed generator before training against it."
            )
        raise DatasetChecksumMismatchError(
            f"dataset checksum mismatch for dataset_id={manifest.dataset_id}: recomputed "
            f"checksum does not match the stored manifest checksum, even though "
            f"generator_version matches ({manifest.generator_version!r}); this suggests the "
            "manifest was tampered with or corrupted."
        )


class GetTrainingRun:
    """Loads a single ``TrainingRunRecord`` by id via ``TrainingRunRepository``."""

    def __init__(self, training_runs: TrainingRunRepository) -> None:
        self._training_runs = training_runs

    async def execute(self, training_run_id: UUID) -> TrainingRunRecord:
        return await self._training_runs.get(training_run_id)


class ListTrainingRuns:
    """Lists every stored ``TrainingRunRecord``, in that repository's
    documented total order."""

    def __init__(self, training_runs: TrainingRunRepository) -> None:
        self._training_runs = training_runs

    async def execute(self) -> list[TrainingRunRecord]:
        return await self._training_runs.list()


class GetModelManifest:
    """Loads one model's immutable manifest, current lifecycle projection,
    and full lifecycle event history together."""

    def __init__(
        self,
        model_manifests: ModelManifestRepository,
        model_lifecycle_events: ModelLifecycleEventRepository,
    ) -> None:
        self._model_manifests = model_manifests
        self._model_lifecycle_events = model_lifecycle_events

    async def execute(
        self, model_id: UUID
    ) -> tuple[ModelManifestRecord, ModelLifecycleProjection, list[ModelLifecycleEventRecord]]:
        manifest = await self._model_manifests.get(model_id)
        projection = await self._model_manifests.get_lifecycle_projection(model_id)
        history = await self._model_lifecycle_events.list_for_model(model_id)
        return manifest, projection, history


class ListModelManifests:
    """Lists every stored ``ModelManifestRecord``, in that repository's
    documented total order."""

    def __init__(self, model_manifests: ModelManifestRepository) -> None:
        self._model_manifests = model_manifests

    async def execute(self) -> list[ModelManifestRecord]:
        return await self._model_manifests.list()


class EvaluateTrainedModel:
    """Runs the injected ``Predictor`` (already built from the same
    parameters ``StartTrainingRun`` computed -- this service never loads
    an artifact) through the unmodified ``BenchmarkRunner`` against the
    model's dataset, persists the result across ``benchmark_runs``/
    ``metric_results``/``predictions`` (Phase 4A's own tables), and -- only
    if the run is not ``status="failed"`` -- transitions the model
    ``TRAINED -> EVALUATED`` and records the linkage atomically via
    ``ModelManifestRepository.record_evaluation``.

    Requires the model's current status to be exactly ``TRAINED``;
    evaluation alone never approves a model, and this service never
    evaluates a model more than once (``record_evaluation`` rejects a
    second linkage attempt).

    Caller/wiring note: unlike every other service in this module, this one
    writes to both the Phase 4A evaluation tables (``benchmark_runs`` et
    al.) and the Phase 4B ``model_manifests`` table in one logical
    operation, and ``model_manifests.evaluation_linkage`` is a real foreign
    key into ``benchmark_runs``. If the injected repositories come from two
    independent sibling unit-of-work sessions (the deliberate default
    elsewhere in this codebase), Postgres cannot see the just-inserted
    ``benchmark_runs`` row from the other, still-uncommitted session when
    ``record_evaluation``'s ``UPDATE`` runs, and the FK check fails. Callers
    of this specific service must supply ``model_manifests`` and
    ``benchmark_runs``/``metric_results``/``predictions``/``dataset_manifests``
    built against **one shared session/transaction** (see
    ``tests/db/test_training_services_postgres.py``'s
    ``_shared_session_bundles`` helper for the pattern) rather than two
    separate ``TrainingPostgresUnitOfWork``/``EvaluationPostgresUnitOfWork``
    contexts.
    """

    def __init__(
        self,
        model_manifests: ModelManifestRepository,
        dataset_manifests: DatasetManifestRepository,
        benchmark_runs: BenchmarkRunRepository,
        metric_results: MetricResultRepository,
        predictions: PredictionRepository,
        predictor: Predictor,
        clock: Clock,
    ) -> None:
        self._model_manifests = model_manifests
        self._dataset_manifests = dataset_manifests
        self._benchmark_runs = benchmark_runs
        self._metric_results = metric_results
        self._predictions = predictions
        self._predictor = predictor
        self._clock = clock
        self._runner = BenchmarkRunner()

    async def execute(self, command: EvaluateTrainedModelCommand) -> BenchmarkRunResult:
        manifest = await self._model_manifests.get(command.model_id)
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.TRAINED:
            raise IllegalLifecycleTransitionError(
                f"model {command.model_id} must be TRAINED to be evaluated, currently "
                f"{projection.current_status}."
            )

        dataset_manifest = await self._dataset_manifests.get(manifest.dataset_manifest_id)
        computed_at = self._clock.now()
        result = self._runner.run(
            dataset_manifest,
            self._predictor,
            metrics_config=MetricsConfig(),
            computed_at=computed_at,
        )

        benchmark_run_id = _new_id()
        run_record = BenchmarkRunRecord(
            benchmark_run_id=benchmark_run_id,
            dataset_id=result.dataset_id,
            predictor_name=result.predictor_name,
            predictor_version=result.predictor_version,
            status=result.status,
            config_manifest=result.config_manifest,
            environment=result.environment,
            warnings=result.warnings,
            disclosure=result.disclosure,
            created_at=computed_at,
        )

        metric_records = [
            MetricResultRecord(
                metric_result_id=_new_id(),
                benchmark_run_id=benchmark_run_id,
                subgroup=None,
                metrics=result.test_metrics,
                created_at=computed_at,
            ),
        ]
        for split_name, report in result.metrics_by_split.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"split:{split_name}",
                    metrics=report,
                    created_at=computed_at,
                )
            )
        for category, report in result.subgroup_by_category.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"category:{category}",
                    metrics=report,
                    created_at=computed_at,
                )
            )
        for severity, report in result.subgroup_by_severity.items():
            metric_records.append(
                MetricResultRecord(
                    metric_result_id=_new_id(),
                    benchmark_run_id=benchmark_run_id,
                    subgroup=f"severity:{severity}",
                    metrics=report,
                    created_at=computed_at,
                )
            )

        prediction_records = [
            PredictionRecord(
                prediction_id=_new_id(),
                benchmark_run_id=benchmark_run_id,
                scenario_id=prediction.scenario_id,
                split=result.scenario_splits[prediction.scenario_id].value,
                label=result.scenario_labels[prediction.scenario_id],
                predicted=prediction,
                created_at=computed_at,
            )
            for prediction in result.predictions
        ]

        # Sequential, not gathered -- same atomicity boundary as RunBenchmark.
        await self._benchmark_runs.add(run_record)
        await self._metric_results.add_many(metric_records)
        await self._predictions.add_many(prediction_records)

        if result.status == "failed":
            raise BenchmarkFailedError(
                f"benchmark run {benchmark_run_id} for model {command.model_id} reported "
                "status='failed' (predictor identity inconsistency); model lifecycle left at "
                "TRAINED, not marked EVALUATED."
            )

        lifecycle_event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=command.model_id,
            previous_state=ModelLifecycleState.TRAINED,
            new_state=ModelLifecycleState.EVALUATED,
            occurred_at=computed_at,
            actor=result.predictor_name,
            actor_type="service",
            rationale=f"Benchmark run {benchmark_run_id} completed with status={result.status}.",
            state_version=projection.state_version + 1,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )
        await self._model_manifests.record_evaluation(
            command.model_id, benchmark_run_id, projection.state_version, lifecycle_event
        )

        return result


def _lifecycle_audit_event(event: ModelLifecycleEventRecord) -> AuditEvent:
    """Builds the central ``audit_events`` record for one human-authorized
    lifecycle transition (Phase 14 task C5; ADR-0004: every state-changing
    action routes through ``record_event``). Built BEFORE the transition is
    applied so an invalid ``reason`` fails before any write. The per-model
    history in ``model_lifecycle_events`` is written by the manifest
    repository and is unchanged; this adds the same fact to the central trail."""
    return record_event(
        action=AuditAction.MODEL_LIFECYCLE_TRANSITIONED,
        subject_type="ModelManifest",
        subject_id=event.model_id,
        actor=event.actor,
        actor_type=event.actor_type,
        occurred_at=event.occurred_at,
        previous_state=event.previous_state.value if event.previous_state else None,
        new_state=event.new_state.value,
        reason=event.rationale,
        details={
            "lifecycle_event_id": str(event.event_id),
            "state_version": str(event.state_version),
        },
    )


class MarkModelCandidate:
    """Explicit ``EVALUATED -> CANDIDATE`` transition. Evaluation alone
    never reaches this state automatically."""

    def __init__(
        self, model_manifests: ModelManifestRepository, audit: AuditRepository, clock: Clock
    ) -> None:
        self._model_manifests = model_manifests
        self._audit = audit
        self._clock = clock

    async def execute(self, command: MarkModelCandidateCommand) -> ModelLifecycleProjection:
        _require_actor_and_rationale(command.actor, command.rationale)
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.EVALUATED:
            raise IllegalLifecycleTransitionError(
                f"model {command.model_id} must be EVALUATED to become a CANDIDATE, currently "
                f"{projection.current_status}."
            )
        event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=command.model_id,
            previous_state=ModelLifecycleState.EVALUATED,
            new_state=ModelLifecycleState.CANDIDATE,
            occurred_at=self._clock.now(),
            actor=command.actor,
            actor_type="human",
            rationale=command.rationale,
            state_version=projection.state_version + 1,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )
        audit_event = _lifecycle_audit_event(event)
        updated = await self._model_manifests.apply_lifecycle_transition(
            command.model_id, projection.state_version, event
        )
        await self._audit.append(audit_event)
        return updated


class RequestModelApproval:
    """Explicit, human-authorized ``CANDIDATE -> APPROVED_FOR_SYNTHETIC_
    EVALUATION`` transition. Requires a non-blank ``actor``/``rationale``.

    Never demotes an existing holder of that status for the same
    ``(feature_set_version, label_definition_version)`` contract --
    ``ModelManifestRepository.apply_lifecycle_transition`` rejects the
    conflict (``ApprovedModelConflictError``, propagated unchanged) rather
    than silently retiring the incumbent. An explicit, separate
    ``RetireModel`` call on the incumbent is required first.
    """

    def __init__(
        self, model_manifests: ModelManifestRepository, audit: AuditRepository, clock: Clock
    ) -> None:
        self._model_manifests = model_manifests
        self._audit = audit
        self._clock = clock

    async def execute(self, command: RequestModelApprovalCommand) -> ModelLifecycleProjection:
        _require_actor_and_rationale(command.actor, command.rationale)
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.CANDIDATE:
            raise IllegalLifecycleTransitionError(
                f"model {command.model_id} must be CANDIDATE to be approved, currently "
                f"{projection.current_status}."
            )
        event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=command.model_id,
            previous_state=ModelLifecycleState.CANDIDATE,
            new_state=ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
            occurred_at=self._clock.now(),
            actor=command.actor,
            actor_type="human",
            rationale=command.rationale,
            state_version=projection.state_version + 1,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )
        audit_event = _lifecycle_audit_event(event)
        updated = await self._model_manifests.apply_lifecycle_transition(
            command.model_id, projection.state_version, event
        )
        await self._audit.append(audit_event)
        return updated


class RejectModel:
    """Explicit, human-authorized ``CANDIDATE -> REJECTED`` transition.
    Requires a non-blank ``actor``/``rationale``."""

    def __init__(
        self, model_manifests: ModelManifestRepository, audit: AuditRepository, clock: Clock
    ) -> None:
        self._model_manifests = model_manifests
        self._audit = audit
        self._clock = clock

    async def execute(self, command: RejectModelCommand) -> ModelLifecycleProjection:
        _require_actor_and_rationale(command.actor, command.rationale)
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status != ModelLifecycleState.CANDIDATE:
            raise IllegalLifecycleTransitionError(
                f"model {command.model_id} must be CANDIDATE to be rejected, currently "
                f"{projection.current_status}."
            )
        event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=command.model_id,
            previous_state=ModelLifecycleState.CANDIDATE,
            new_state=ModelLifecycleState.REJECTED,
            occurred_at=self._clock.now(),
            actor=command.actor,
            actor_type="human",
            rationale=command.rationale,
            state_version=projection.state_version + 1,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )
        audit_event = _lifecycle_audit_event(event)
        updated = await self._model_manifests.apply_lifecycle_transition(
            command.model_id, projection.state_version, event
        )
        await self._audit.append(audit_event)
        return updated


class RetireModel:
    """Explicit, human-authorized retirement from either ``CANDIDATE`` or
    ``APPROVED_FOR_SYNTHETIC_EVALUATION`` to ``RETIRED`` (the two legal
    predecessor states, ADR-0012 Section N). Requires a non-blank
    ``actor``/``rationale``. The full historical record (every prior
    lifecycle event) is preserved -- retirement only appends one more
    event, never rewrites or removes any existing one."""

    _LEGAL_PREDECESSORS = (
        ModelLifecycleState.CANDIDATE,
        ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION,
    )

    def __init__(
        self, model_manifests: ModelManifestRepository, audit: AuditRepository, clock: Clock
    ) -> None:
        self._model_manifests = model_manifests
        self._audit = audit
        self._clock = clock

    async def execute(self, command: RetireModelCommand) -> ModelLifecycleProjection:
        _require_actor_and_rationale(command.actor, command.rationale)
        projection = await self._model_manifests.get_lifecycle_projection(command.model_id)
        if projection.current_status not in self._LEGAL_PREDECESSORS:
            raise IllegalLifecycleTransitionError(
                f"model {command.model_id} must be CANDIDATE or "
                "APPROVED_FOR_SYNTHETIC_EVALUATION to be retired, currently "
                f"{projection.current_status}."
            )
        event = ModelLifecycleEventRecord(
            event_id=_new_id(),
            model_id=command.model_id,
            previous_state=projection.current_status,
            new_state=ModelLifecycleState.RETIRED,
            occurred_at=self._clock.now(),
            actor=command.actor,
            actor_type="human",
            rationale=command.rationale,
            state_version=projection.state_version + 1,
            lifecycle_schema_version=_LIFECYCLE_SCHEMA_VERSION,
        )
        audit_event = _lifecycle_audit_event(event)
        updated = await self._model_manifests.apply_lifecycle_transition(
            command.model_id, projection.state_version, event
        )
        await self._audit.append(audit_event)
        return updated
