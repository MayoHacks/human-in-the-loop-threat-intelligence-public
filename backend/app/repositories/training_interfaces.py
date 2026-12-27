"""Async repository Protocols for the Phase 4B training/model-governance
tables (ADR-0012).

Sibling to ``app.repositories.evaluation_interfaces``, not a modification of
it: these six Protocols cover the ``training_runs``, ``hyperparameter_trials``,
``calibration_results``, ``model_manifests``, ``model_artifacts``, and
``model_lifecycle_events`` tables defined in ``app.db.training_models``.

Every method here is ``async def`` and speaks only in the row-shaped types
from ``app.repositories.training_records``, raising only
``app.repositories.errors`` types -- ``RecordNotFoundError``,
``DuplicateIdentifierError``, and the four ADR-0012 types,
``ConcurrentLifecycleModificationError``/``InvalidLifecycleEventError``/
``EvaluationLinkageConflictError``/``ApprovedModelConflictError``. No
adapter-specific type may ever appear in one of these signatures, for the
same reason stated in ``app.repositories.interfaces``'s own module docstring.
"""

from typing import Protocol
from uuid import UUID

from app.repositories.training_records import (
    CalibrationResultRecord,
    HyperparameterTrialRecord,
    ModelArtifactRecord,
    ModelLifecycleEventRecord,
    ModelLifecycleProjection,
    ModelManifestRecord,
    TrainingRunRecord,
)


class TrainingRunRepository(Protocol):
    """Stores ``TrainingRunRecord`` records, addressed by
    ``training_run_id``.

    ``add`` raises ``DuplicateIdentifierError`` if
    ``record.training_run_id`` is already present. ``get`` raises
    ``RecordNotFoundError`` if no run with the given id exists. ``list``
    returns every stored run ordered by ``(created_at, training_run_id)``
    -- the explicit total order every adapter must produce, never
    insertion or adapter-native order.
    """

    async def add(self, record: TrainingRunRecord) -> None: ...

    async def get(self, training_run_id: UUID) -> TrainingRunRecord: ...

    async def list(self) -> list[TrainingRunRecord]: ...


class HyperparameterTrialRepository(Protocol):
    """Stores ``HyperparameterTrialRecord`` records, queried by the
    training run they belong to.

    Each record already carries its own ``training_run_id``, so
    ``add_many`` takes no separate id parameter; it raises
    ``DuplicateIdentifierError`` if any record's ``trial_id`` is already
    present (no partial write: an adapter must either persist every record
    in the batch or none of them). ``list_for_run`` returns every record
    whose ``training_run_id`` matches, ordered by ``candidate_index`` --
    the explicit total order every adapter must produce, matching the
    deterministic grid order ``app.training.hyperparameters
    .select_hyperparameters`` itself iterates in. A ``training_run_id``
    with no matching records returns an empty list; this is a query by
    foreign key, not a lookup by primary identifier, so it never raises
    ``RecordNotFoundError``.
    """

    async def add_many(self, records: list[HyperparameterTrialRecord]) -> None: ...

    async def list_for_run(self, training_run_id: UUID) -> list[HyperparameterTrialRecord]: ...


class CalibrationResultRepository(Protocol):
    """Stores ``CalibrationResultRecord`` records, addressed by the model
    they belong to.

    ``add`` raises ``DuplicateIdentifierError`` if a calibration result
    already exists for ``record.model_id`` (at most one calibration
    attempt per model in this design) or if ``record.calibration_result_id``
    is already present. ``get_for_model`` raises ``RecordNotFoundError`` if
    no calibration result exists for the given ``model_id``.
    """

    async def add(self, record: CalibrationResultRecord) -> None: ...

    async def get_for_model(self, model_id: UUID) -> CalibrationResultRecord: ...


class ModelManifestRepository(Protocol):
    """Stores ``ModelManifestRecord`` rows and owns the atomic lifecycle-
    projection/event-log write path (ADR-0012).

    ``add`` is the **only** way a model manifest is created, and it always
    inserts with ``current_status=TRAINED``, ``state_version=0`` --
    training alone can never create any other initial status. It requires
    ``initial_event`` to already be the matching initial
    ``ModelLifecycleEventRecord`` (``previous_state=None``,
    ``new_state=TRAINED``, ``state_version=0``, ``model_id=record.model_id``)
    and inserts both the manifest row and the initial event row
    atomically; a mismatched ``initial_event`` shape raises
    ``InvalidLifecycleEventError`` before anything is written. Raises
    ``DuplicateIdentifierError`` if ``record.model_id`` is already present.

    ``get``/``list`` return only the immutable ``ModelManifestRecord``
    portion; use ``get_lifecycle_projection`` for the current mutable
    status. ``get`` raises ``RecordNotFoundError`` if no manifest with the
    given id exists. ``list`` returns every stored manifest ordered by
    ``(created_at, model_id)``.

    ``apply_lifecycle_transition`` is the **only** way ``current_status``/
    ``state_version`` ever change after creation for every transition except
    ``TRAINED -> EVALUATED`` (see ``record_evaluation`` below), and the only
    other way a ``model_lifecycle_events`` row is ever inserted. It
    atomically: (1) conditionally updates ``model_manifests`` WHERE
    ``state_version = expected_state_version``, and (2) inserts ``event``
    -- both in the same transaction. Raises ``ConcurrentLifecycleModification
    Error`` if no row matched step (1) (either the model does not exist --
    checked and, if so, ``RecordNotFoundError`` is raised instead -- or
    ``expected_state_version`` is stale). Raises ``InvalidLifecycleEventError``
    if ``event.state_version != expected_state_version + 1`` (preventing any
    version gap) or if ``event.model_id != model_id``. Legal-transition-table
    validation (e.g. ``CANDIDATE`` may not jump directly to ``RETIRED`` in one
    step per some future rule) is deliberately **not** this method's or this
    Protocol's responsibility -- that is an application-service concern, per
    ADR-0012 Section N.

    **Single-approved-model invariant.** When ``event.new_state ==
    APPROVED_FOR_SYNTHETIC_EVALUATION``, an adapter must reject the
    transition with ``ApprovedModelConflictError`` if another model already
    holds that status for the same ``(feature_set_version,
    label_definition_version)`` contract as ``model_id``'s own manifest --
    enforced at the database layer (a partial unique index on Postgres) so
    it holds even under real concurrent writers, with matching in-memory
    behavior. This method never demotes an existing holder itself; an
    explicit, separate ``RETIRED`` transition on that holder is required
    first (an application-service concern, not this repository's).

    ``record_evaluation`` is the **only** other way ``model_manifests`` is
    ever mutated after creation: it atomically sets
    ``evaluation_linkage = benchmark_run_id``, transitions
    ``current_status`` from ``TRAINED`` to ``EVALUATED``, and inserts the
    matching lifecycle event -- a fusion of ``apply_lifecycle_transition``
    with one extra column write, kept as its own method rather than a
    generic "update any column" method precisely because ``evaluation_
    linkage`` is the one column besides the lifecycle projection that is
    ever mutated post-creation, and only in lockstep with this one specific
    transition. Raises ``InvalidLifecycleEventError`` for the same shape
    violations as ``apply_lifecycle_transition`` (plus requiring
    ``lifecycle_event.previous_state == TRAINED`` and ``.new_state ==
    EVALUATED``), ``ConcurrentLifecycleModificationError`` for a stale
    ``expected_state_version``, ``RecordNotFoundError`` if ``model_id``
    does not exist, and ``EvaluationLinkageConflictError`` if
    ``evaluation_linkage`` is already set for this model (checked in the
    same conditional ``UPDATE``, so a racing double-evaluation attempt
    cannot both succeed).
    """

    async def add(
        self, record: ModelManifestRecord, *, initial_event: ModelLifecycleEventRecord
    ) -> None: ...

    async def get(self, model_id: UUID) -> ModelManifestRecord: ...

    async def list(self) -> list[ModelManifestRecord]: ...

    async def get_lifecycle_projection(self, model_id: UUID) -> ModelLifecycleProjection: ...

    async def apply_lifecycle_transition(
        self, model_id: UUID, expected_state_version: int, event: ModelLifecycleEventRecord
    ) -> ModelLifecycleProjection: ...

    async def record_evaluation(
        self,
        model_id: UUID,
        benchmark_run_id: UUID,
        expected_state_version: int,
        lifecycle_event: ModelLifecycleEventRecord,
    ) -> ModelLifecycleProjection: ...


class ModelLifecycleEventRepository(Protocol):
    """Read-only query surface over the append-only
    ``model_lifecycle_events`` log.

    There is deliberately no ``add``/``append`` method on this Protocol --
    every event is inserted only via
    ``ModelManifestRepository.add``/``.apply_lifecycle_transition``, so it
    is structurally impossible to append an event through any other path.
    ``list_for_model`` returns every event for ``model_id`` ordered by
    ``state_version`` ascending -- folding this list must reconstruct
    exactly the projection ``ModelManifestRepository
    .get_lifecycle_projection`` returns (the authoritative-record
    guarantee, ADR-0012 Section N). A ``model_id`` with no events returns
    an empty list rather than raising.
    """

    async def list_for_model(self, model_id: UUID) -> list[ModelLifecycleEventRecord]: ...


class ModelArtifactRepository(Protocol):
    """Stores ``ModelArtifactRecord`` metadata rows -- never artifact
    bytes (ADR-0012 Section L; artifact serialization/filesystem I/O is a
    later task).

    ``add`` raises ``DuplicateIdentifierError`` if ``record.artifact_id``
    is already present, or if a row already exists for ``record.model_id``
    (exactly one artifact per model in this design). ``get``/``get_for_model``
    raise ``RecordNotFoundError`` if no matching row exists.
    """

    async def add(self, record: ModelArtifactRecord) -> None: ...

    async def get(self, artifact_id: UUID) -> ModelArtifactRecord: ...

    async def get_for_model(self, model_id: UUID) -> ModelArtifactRecord: ...
