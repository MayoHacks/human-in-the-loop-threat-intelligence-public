"""Async in-memory repository adapters for the six Phase 4B training/
model-governance tables (ADR-0012).

Sibling to ``app.adapters.memory_evaluation``, same conventions: plain
in-process ``dict``-backed storage, no I/O, deep-copy on every write and
read (returned-object isolation), sequential-only execution.

``InMemoryModelManifestRepository`` enforces the exact same optimistic-
concurrency and version-gap invariants
``app.adapters.postgres.training_repositories.PostgresModelManifestRepository``
does, so the shared contract-test suite passes identically against both
adapters -- there is no real concurrency to defend against in-process, but
the *rules* (matching ``expected_state_version``, ``event.state_version ==
expected_state_version + 1``, hard-coded ``TRAINED`` initial status) are
part of the Protocol's documented contract, not just an artifact of
Postgres's transaction model.
"""

from dataclasses import dataclass, field
from uuid import UUID

from app.repositories.errors import (
    ApprovedModelConflictError,
    ConcurrentLifecycleModificationError,
    DuplicateIdentifierError,
    EvaluationLinkageConflictError,
    InvalidLifecycleEventError,
    RecordNotFoundError,
)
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
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelLifecycleState,
    ModelManifestRecord,
    TrainingRunRecord,
)


class InMemoryTrainingRunRepository:
    """In-memory ``TrainingRunRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._runs: dict[UUID, TrainingRunRecord] = {}

    async def add(self, record: TrainingRunRecord) -> None:
        if record.training_run_id in self._runs:
            raise DuplicateIdentifierError(
                f"TrainingRunRecord {record.training_run_id} already exists."
            )
        self._runs[record.training_run_id] = record.model_copy(deep=True)

    async def get(self, training_run_id: UUID) -> TrainingRunRecord:
        try:
            stored = self._runs[training_run_id]
        except KeyError:
            raise RecordNotFoundError(f"TrainingRunRecord {training_run_id} not found.") from None
        return stored.model_copy(deep=True)

    async def list(self) -> list[TrainingRunRecord]:
        ordered = sorted(
            self._runs.values(), key=lambda record: (record.created_at, record.training_run_id)
        )
        return [record.model_copy(deep=True) for record in ordered]


class InMemoryHyperparameterTrialRepository:
    """In-memory ``HyperparameterTrialRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour, including
    ``add_many``'s all-or-nothing batch semantics)."""

    def __init__(self) -> None:
        self._trials: dict[UUID, HyperparameterTrialRecord] = {}

    async def add_many(self, records: list[HyperparameterTrialRecord]) -> None:
        if not records:
            return
        batch_ids = [record.trial_id for record in records]
        duplicate_within_batch = {
            trial_id for trial_id in batch_ids if batch_ids.count(trial_id) > 1
        }
        if duplicate_within_batch:
            raise DuplicateIdentifierError(
                f"HyperparameterTrialRecord id(s) {sorted(duplicate_within_batch)} appear "
                "more than once in the same add_many batch."
            )
        already_present = [trial_id for trial_id in batch_ids if trial_id in self._trials]
        if already_present:
            raise DuplicateIdentifierError(
                f"HyperparameterTrialRecord id(s) {already_present} already exist."
            )
        for record in records:
            self._trials[record.trial_id] = record.model_copy(deep=True)

    async def list_for_run(self, training_run_id: UUID) -> list[HyperparameterTrialRecord]:
        matches = [
            record for record in self._trials.values() if record.training_run_id == training_run_id
        ]
        matches.sort(key=lambda record: record.candidate_index)
        return [record.model_copy(deep=True) for record in matches]


class InMemoryCalibrationResultRepository:
    """In-memory ``CalibrationResultRepository`` (see that Protocol's
    docstring for the behaviour contract this must honour)."""

    def __init__(self) -> None:
        self._results: dict[UUID, CalibrationResultRecord] = {}

    async def add(self, record: CalibrationResultRecord) -> None:
        if record.calibration_result_id in self._results:
            raise DuplicateIdentifierError(
                f"CalibrationResultRecord {record.calibration_result_id} already exists."
            )
        if any(existing.model_id == record.model_id for existing in self._results.values()):
            raise DuplicateIdentifierError(
                f"CalibrationResultRecord for model_id={record.model_id} already exists."
            )
        self._results[record.calibration_result_id] = record.model_copy(deep=True)

    async def get_for_model(self, model_id: UUID) -> CalibrationResultRecord:
        for existing in self._results.values():
            if existing.model_id == model_id:
                return existing.model_copy(deep=True)
        raise RecordNotFoundError(f"CalibrationResultRecord for model_id={model_id} not found.")


class InMemoryModelArtifactRepository:
    """In-memory ``ModelArtifactRepository`` (see that Protocol's docstring
    for the behaviour contract this must honour). Stores metadata only --
    never artifact bytes."""

    def __init__(self) -> None:
        self._artifacts: dict[UUID, ModelArtifactRecord] = {}

    async def add(self, record: ModelArtifactRecord) -> None:
        if record.artifact_id in self._artifacts:
            raise DuplicateIdentifierError(
                f"ModelArtifactRecord {record.artifact_id} already exists."
            )
        if any(existing.model_id == record.model_id for existing in self._artifacts.values()):
            raise DuplicateIdentifierError(
                f"ModelArtifactRecord for model_id={record.model_id} already exists."
            )
        self._artifacts[record.artifact_id] = record.model_copy(deep=True)

    async def get(self, artifact_id: UUID) -> ModelArtifactRecord:
        try:
            stored = self._artifacts[artifact_id]
        except KeyError:
            raise RecordNotFoundError(f"ModelArtifactRecord {artifact_id} not found.") from None
        return stored.model_copy(deep=True)

    async def get_for_model(self, model_id: UUID) -> ModelArtifactRecord:
        for existing in self._artifacts.values():
            if existing.model_id == model_id:
                return existing.model_copy(deep=True)
        raise RecordNotFoundError(f"ModelArtifactRecord for model_id={model_id} not found.")


class InMemoryModelLifecycleEventRepository:
    """In-memory ``ModelLifecycleEventRepository``.

    Shares its backing ``dict`` with the ``InMemoryModelManifestRepository``
    instance passed at construction time -- there is deliberately no
    ``add``/``append`` method here; see that Protocol's docstring."""

    def __init__(self, events: dict[UUID, list[ModelLifecycleEventRecord]]) -> None:
        self._events = events

    async def list_for_model(self, model_id: UUID) -> list[ModelLifecycleEventRecord]:
        events = self._events.get(model_id, [])
        ordered = sorted(events, key=lambda event: event.state_version)
        return [event.model_copy(deep=True) for event in ordered]


class InMemoryModelManifestRepository:
    """In-memory ``ModelManifestRepository`` (see that Protocol's docstring
    for the full behaviour contract). Enforces the same optimistic-
    concurrency and version-gap invariants the Postgres adapter does."""

    def __init__(self) -> None:
        self._manifests: dict[UUID, ModelManifestRecord] = {}
        self._projections: dict[UUID, ModelLifecycleProjection] = {}
        self._events: dict[UUID, list[ModelLifecycleEventRecord]] = {}

    def events_repository(self) -> InMemoryModelLifecycleEventRepository:
        """Builds the paired ``ModelLifecycleEventRepository`` sharing this
        instance's backing event store -- used by
        ``build_in_memory_training_repository_bundle`` to wire both
        repositories to the same underlying data."""
        return InMemoryModelLifecycleEventRepository(self._events)

    async def add(
        self, record: ModelManifestRecord, *, initial_event: ModelLifecycleEventRecord
    ) -> None:
        if initial_event.model_id != record.model_id:
            raise InvalidLifecycleEventError(
                f"initial_event.model_id ({initial_event.model_id}) must equal "
                f"record.model_id ({record.model_id})."
            )
        if initial_event.previous_state is not None:
            raise InvalidLifecycleEventError(
                "initial_event.previous_state must be None for a model's first event, got "
                f"{initial_event.previous_state!r}."
            )
        if initial_event.new_state != ModelLifecycleState.TRAINED:
            raise InvalidLifecycleEventError(
                f"initial_event.new_state must be {ModelLifecycleState.TRAINED!r}, got "
                f"{initial_event.new_state!r}."
            )
        if initial_event.state_version != 0:
            raise InvalidLifecycleEventError(
                f"initial_event.state_version must be 0, got {initial_event.state_version}."
            )
        if record.model_id in self._manifests:
            raise DuplicateIdentifierError(f"ModelManifestRecord {record.model_id} already exists.")

        self._manifests[record.model_id] = record.model_copy(deep=True)
        self._projections[record.model_id] = ModelLifecycleProjection(
            model_id=record.model_id,
            current_status=ModelLifecycleState.TRAINED,
            state_version=0,
            updated_at=initial_event.occurred_at,
        )
        self._events.setdefault(record.model_id, []).append(initial_event.model_copy(deep=True))

    async def get(self, model_id: UUID) -> ModelManifestRecord:
        try:
            stored = self._manifests[model_id]
        except KeyError:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.") from None
        return stored.model_copy(deep=True)

    async def list(self) -> list[ModelManifestRecord]:
        ordered = sorted(
            self._manifests.values(), key=lambda record: (record.created_at, record.model_id)
        )
        return [record.model_copy(deep=True) for record in ordered]

    async def get_lifecycle_projection(self, model_id: UUID) -> ModelLifecycleProjection:
        try:
            stored = self._projections[model_id]
        except KeyError:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.") from None
        return stored.model_copy(deep=True)

    async def apply_lifecycle_transition(
        self, model_id: UUID, expected_state_version: int, event: ModelLifecycleEventRecord
    ) -> ModelLifecycleProjection:
        if event.model_id != model_id:
            raise InvalidLifecycleEventError(
                f"event.model_id ({event.model_id}) must equal model_id ({model_id})."
            )
        if event.state_version != expected_state_version + 1:
            raise InvalidLifecycleEventError(
                f"event.state_version ({event.state_version}) must equal "
                f"expected_state_version + 1 ({expected_state_version + 1}); a version gap "
                "or an out-of-order transition is not permitted."
            )
        if model_id not in self._projections:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")

        current = self._projections[model_id]
        if current.state_version != expected_state_version:
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: expected_state_version={expected_state_version} did not "
                "match the currently stored state_version; re-fetch the current lifecycle "
                "projection and retry."
            )

        if event.new_state == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION:
            self._check_no_other_approved_model_for_contract(model_id)

        existing_versions = {e.state_version for e in self._events.get(model_id, [])}
        if event.state_version in existing_versions:
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: a lifecycle event for state_version="
                f"{event.state_version} already exists (concurrent transition)."
            )

        self._projections[model_id] = ModelLifecycleProjection(
            model_id=model_id,
            current_status=event.new_state,
            state_version=event.state_version,
            updated_at=event.occurred_at,
        )
        self._events.setdefault(model_id, []).append(event.model_copy(deep=True))
        return self._projections[model_id].model_copy(deep=True)

    def _check_no_other_approved_model_for_contract(self, model_id: UUID) -> None:
        """Mirrors Postgres's partial unique index
        (``uq_model_manifests_one_approved_per_contract``): raises
        ``ApprovedModelConflictError`` if any *other* model already holds
        ``APPROVED_FOR_SYNTHETIC_EVALUATION`` for the same
        ``(feature_set_version, label_definition_version)`` contract as
        ``model_id``'s own manifest. Never demotes the existing holder."""
        manifest = self._manifests[model_id]
        for other_id, other_manifest in self._manifests.items():
            if other_id == model_id:
                continue
            if (
                other_manifest.feature_set_version != manifest.feature_set_version
                or other_manifest.label_definition_version != manifest.label_definition_version
            ):
                continue
            other_projection = self._projections.get(other_id)
            if (
                other_projection is not None
                and other_projection.current_status
                == ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION
            ):
                raise ApprovedModelConflictError(
                    f"model_id={other_id} already holds APPROVED_FOR_SYNTHETIC_EVALUATION for "
                    f"contract (feature_set_version={manifest.feature_set_version!r}, "
                    f"label_definition_version={manifest.label_definition_version!r}); an "
                    "explicit retirement of that model is required before this one can be "
                    "approved."
                )

    async def record_evaluation(
        self,
        model_id: UUID,
        benchmark_run_id: UUID,
        expected_state_version: int,
        lifecycle_event: ModelLifecycleEventRecord,
    ) -> ModelLifecycleProjection:
        if lifecycle_event.model_id != model_id:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.model_id ({lifecycle_event.model_id}) must equal "
                f"model_id ({model_id})."
            )
        if lifecycle_event.previous_state != ModelLifecycleState.TRAINED:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.previous_state must be {ModelLifecycleState.TRAINED!r}, got "
                f"{lifecycle_event.previous_state!r}."
            )
        if lifecycle_event.new_state != ModelLifecycleState.EVALUATED:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.new_state must be {ModelLifecycleState.EVALUATED!r}, got "
                f"{lifecycle_event.new_state!r}."
            )
        if lifecycle_event.state_version != expected_state_version + 1:
            raise InvalidLifecycleEventError(
                f"lifecycle_event.state_version ({lifecycle_event.state_version}) must equal "
                f"expected_state_version + 1 ({expected_state_version + 1}); a version gap "
                "or an out-of-order transition is not permitted."
            )
        if model_id not in self._manifests:
            raise RecordNotFoundError(f"ModelManifestRecord {model_id} not found.")

        stored_manifest = self._manifests[model_id]
        if stored_manifest.evaluation_linkage is not None:
            raise EvaluationLinkageConflictError(
                f"model_id={model_id} already has an evaluation_linkage recorded "
                f"({stored_manifest.evaluation_linkage}); a model can be linked to a benchmark "
                "run at most once."
            )

        current = self._projections[model_id]
        if current.state_version != expected_state_version:
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: expected_state_version={expected_state_version} did not "
                "match the currently stored state_version; re-fetch the current lifecycle "
                "projection and retry."
            )

        existing_versions = {e.state_version for e in self._events.get(model_id, [])}
        if lifecycle_event.state_version in existing_versions:
            raise ConcurrentLifecycleModificationError(
                f"model_id={model_id}: a lifecycle event for state_version="
                f"{lifecycle_event.state_version} already exists (concurrent transition)."
            )

        self._manifests[model_id] = stored_manifest.model_copy(
            update={"evaluation_linkage": benchmark_run_id}
        )
        self._projections[model_id] = ModelLifecycleProjection(
            model_id=model_id,
            current_status=lifecycle_event.new_state,
            state_version=lifecycle_event.state_version,
            updated_at=lifecycle_event.occurred_at,
        )
        self._events.setdefault(model_id, []).append(lifecycle_event.model_copy(deep=True))
        return self._projections[model_id].model_copy(deep=True)


@dataclass(frozen=True)
class InMemoryTrainingRepositoryBundle:
    """One instance of each in-memory training repository.

    Deliberately not a module-level singleton -- construct a fresh bundle
    via ``build_in_memory_training_repository_bundle`` per isolated unit of
    work (e.g. once per test), so no two callers can observe each other's
    writes through shared storage.
    """

    training_runs: TrainingRunRepository = field(default_factory=InMemoryTrainingRunRepository)
    hyperparameter_trials: HyperparameterTrialRepository = field(
        default_factory=InMemoryHyperparameterTrialRepository
    )
    calibration_results: CalibrationResultRepository = field(
        default_factory=InMemoryCalibrationResultRepository
    )
    model_manifests: ModelManifestRepository = field(
        default_factory=InMemoryModelManifestRepository
    )
    model_lifecycle_events: ModelLifecycleEventRepository = field(init=False)
    model_artifacts: ModelArtifactRepository = field(
        default_factory=InMemoryModelArtifactRepository
    )

    def __post_init__(self) -> None:
        manifests = self.model_manifests
        assert isinstance(manifests, InMemoryModelManifestRepository)
        object.__setattr__(self, "model_lifecycle_events", manifests.events_repository())


def build_in_memory_training_repository_bundle() -> InMemoryTrainingRepositoryBundle:
    """Construct a fresh ``InMemoryTrainingRepositoryBundle`` with
    independent, empty storage in every repository. Call this once per
    isolated unit of work rather than sharing one bundle across callers
    that must not see each other's writes."""
    return InMemoryTrainingRepositoryBundle()
