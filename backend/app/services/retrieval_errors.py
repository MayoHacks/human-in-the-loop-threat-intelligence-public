"""Application-layer errors for the Phase 5A retrieval services (ADR-0013,
Task 5A-3).

Sibling to ``app.services.errors``/``app.services.training_errors``, same
rule: repository-layer errors (``RecordNotFoundError``,
``OwnershipIntegrityError``, ``ChecksumIntegrityError``) are allowed to
propagate through ``app.services.retrieval`` unchanged -- the type below
only covers a failure mode that originates in the service layer itself,
with no existing typed equivalent.
"""

from app.services.errors import ApplicationServiceError


class ScenarioNotInDatasetSnapshotError(ApplicationServiceError):
    """Raised by ``CreateEvidenceBundleForScenario``/
    ``RetrieveEvidenceForScenario`` when the requested ``scenario_id`` does
    not belong to the regenerated dataset snapshot named by
    ``dataset_snapshot_id`` -- mirrors
    ``app.services.training_errors.ScenarioNotInSnapshotError``'s identical
    meaning at this task's own service boundary (a distinct type, not a
    reuse of that Phase 4B, inference-specific error class)."""


class NoGroundTruthLabelsForScenarioError(ApplicationServiceError):
    """Raised by ``RunRetrievalBenchmark`` (Task 5A-5) when a requested
    ``scenario_id`` has zero registered ``RetrievalGroundTruthLabel`` rows --
    a benchmark cannot score a scenario against ground truth that does not
    exist, and this is rejected loudly rather than silently skipped."""
