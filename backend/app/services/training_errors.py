"""Application-layer errors for the Phase 4B training services (ADR-0012).

Sibling to ``app.services.errors``, same rule: repository-layer errors
(``RecordNotFoundError``, ``DuplicateIdentifierError``,
``ConcurrentLifecycleModificationError``, ``InvalidLifecycleEventError``,
``EvaluationLinkageConflictError``, ``ApprovedModelConflictError``,
``ArtifactStoreError``) and training-domain errors (``UnsupportedAlgorithmError``,
``UnknownTrainingConfigVersionError``, ``UnknownHyperparameterGridVersionError``,
``IncompatibleFeatureSchemaError``) are allowed to propagate through
``app.services.training`` unchanged -- these types below only cover
failure modes that originate in the service layer itself, with no
existing typed equivalent.
"""

from app.services.errors import ApplicationServiceError


class InsufficientTrainingDataError(ApplicationServiceError):
    """Raised when a dataset snapshot's ``TRAIN`` or ``VALIDATION``
    population is empty -- there is nothing to fit/tune/calibrate/
    threshold against."""


class TrainingFailedError(ApplicationServiceError):
    """Raised when the pure training computation (preprocessing,
    hyperparameter selection, calibration, threshold selection, or
    abstention-policy construction) fails for a reason with no more
    specific typed error -- wraps the underlying exception rather than
    letting a library-internal exception propagate raw."""


class ArtifactVerificationFailedError(ApplicationServiceError):
    """Raised by ``StartTrainingRun`` when the checksum an ``ArtifactStore
    .write`` call reports back does not match the checksum computed
    locally over the same payload before it was sent -- the artifact
    write is never trusted on the store's word alone."""


class BenchmarkFailedError(ApplicationServiceError):
    """Raised by ``EvaluateTrainedModel`` when ``BenchmarkRunner`` reports
    ``status="failed"`` (predictor-identity inconsistency across
    predictions) -- the model is never transitioned to ``EVALUATED`` in
    that case, even though the benchmark tables are still persisted for
    debugging, mirroring Phase 4A's own persist-always-record-status-
    honestly convention."""


class IllegalLifecycleTransitionError(ApplicationServiceError):
    """Raised by a lifecycle service (``EvaluateTrainedModel``,
    ``MarkModelCandidate``, ``RequestModelApproval``, ``RejectModel``,
    ``RetireModel``) when the model's current status does not satisfy that
    transition's required precondition (e.g. attempting to approve a model
    that is not currently ``CANDIDATE``)."""


class MissingActorOrRationaleError(ApplicationServiceError):
    """Raised by a human-authority lifecycle service
    (``MarkModelCandidate``, ``RequestModelApproval``, ``RejectModel``,
    ``RetireModel``) when ``actor`` or ``rationale`` is blank."""


class ArtifactChecksumMismatchError(ApplicationServiceError):
    """Raised by ``TrustedArtifactLoader`` when an artifact's recomputed
    checksum does not match the checksum registered on its
    ``ModelArtifactRecord`` -- the artifact bytes were tampered with or
    corrupted after being written. Raised before any JSON parsing is
    attempted."""


class ArtifactManifestMismatchError(ApplicationServiceError):
    """Raised by ``TrustedArtifactLoader`` when a structurally valid,
    checksum-verified artifact's self-described identity, contract,
    schema, or dependency metadata does not exactly match the registered
    ``ModelManifestRecord``/``TrainingRunRecord`` -- e.g. the artifact
    file at a registered path was swapped for a different, otherwise
    well-formed artifact."""


class ModelNotApprovedError(ApplicationServiceError):
    """Raised when an operation requires
    ``ModelLifecycleState.APPROVED_FOR_SYNTHETIC_EVALUATION`` but the
    model's current lifecycle status is anything else."""


class DatasetSnapshotIntegrityError(ApplicationServiceError):
    """Raised by ``RunTrustedModelInference`` when the requested dataset
    snapshot's regenerated checksum does not match its stored manifest, or
    when its recorded ``generator_version`` differs from the installed
    generator -- wraps ``app.evaluation.benchmark
    .DatasetChecksumMismatchError``/``DatasetGeneratorVersionMismatchError``
    with the same meaning at this service's own boundary."""


class ScenarioNotInSnapshotError(ApplicationServiceError):
    """Raised by ``RunTrustedModelInference`` when the requested
    ``scenario_id`` does not belong to the regenerated dataset snapshot
    named by ``dataset_snapshot_id``."""


class HoldoutAccessNotAuthorizedError(ApplicationServiceError):
    """Raised by ``RunTrustedModelInference`` when the requested scenario
    belongs to the ``HOLDOUT`` split. No holdout-authorization mechanism
    exists yet in this codebase (``model_holdout_authorizations`` was
    never built in Task #5/#8/#9) -- every ``HOLDOUT`` scenario is
    unconditionally refused for inference until that later, separately
    approved capability exists; this is a stricter, fail-closed posture,
    not a relaxed one."""


class InferenceFeatureSetMismatchError(ApplicationServiceError):
    """Raised by ``RunTrustedModelInference`` when the requested dataset
    snapshot's ``feature_set_version``/``label_definition_version`` does
    not match the approved model's own manifest -- the model was not
    trained under the same feature/label contract as the requested
    snapshot."""
