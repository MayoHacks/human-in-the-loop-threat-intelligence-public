"""A structural seam between concrete training repository bundles
(ADR-0012).

Deliberately a **sibling** to ``app.repositories.bundle.RepositoryBundle``
and to ``app.repositories.evaluation_bundle.EvaluationRepositoryBundle``,
not merged into either -- training runs are triggered out-of-band
(CLI/script, a later task), not per-HTTP-request, so a separate bundle
keeps every existing bundle's blast radius at zero, exactly mirroring
``EvaluationRepositoryBundle``'s own rationale.
"""

from typing import Protocol

from app.repositories.training_interfaces import (
    CalibrationResultRepository,
    HyperparameterTrialRepository,
    ModelArtifactRepository,
    ModelLifecycleEventRepository,
    ModelManifestRepository,
    TrainingRunRepository,
)


class TrainingRepositoryBundle(Protocol):
    """One instance of each of the six Phase 4B training repository
    Protocols.

    Read-only by convention (callers read ``.training_runs``,
    ``.model_manifests``, etc. and never reassign them); a frozen
    dataclass is the expected concrete shape, but this Protocol only
    requires attribute presence and type, not the enforcement mechanism a
    given implementation uses.
    """

    @property
    def training_runs(self) -> TrainingRunRepository: ...

    @property
    def hyperparameter_trials(self) -> HyperparameterTrialRepository: ...

    @property
    def calibration_results(self) -> CalibrationResultRepository: ...

    @property
    def model_manifests(self) -> ModelManifestRepository: ...

    @property
    def model_lifecycle_events(self) -> ModelLifecycleEventRepository: ...

    @property
    def model_artifacts(self) -> ModelArtifactRepository: ...
