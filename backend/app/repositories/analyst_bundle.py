"""A structural seam between concrete Phase 6 Task 6D repository bundles
(ADR-0014 D11).

Deliberately a **sibling** to ``app.repositories.bundle.RepositoryBundle``,
``app.repositories.evaluation_bundle.EvaluationRepositoryBundle``,
``app.repositories.training_bundle.TrainingRepositoryBundle``, and
``app.repositories.retrieval_bundle.RetrievalRepositoryBundle`` -- never
merged into any of them. Phase 6 writes are triggered out-of-band
(CLI/service, Task 6E), not per-HTTP-request, exactly like the retrieval/
training/evaluation bundles before it; keeping this a separate module means
every existing bundle's blast radius from this addition stays at zero (see
``app.repositories.retrieval_bundle``'s module docstring for the identical
rationale one phase earlier).
"""

from typing import Protocol

from app.repositories.analyst_interfaces import (
    AnalystOutputRepository,
    GenerationAttemptRepository,
    VerificationResultRepository,
)


class AnalystRepositoryBundle(Protocol):
    """One instance of each Task 6D repository Protocol.

    Read-only by convention (callers read ``.generation_attempts``,
    ``.analyst_outputs``, ``.verification_results`` and never reassign
    them); a frozen dataclass is the expected concrete shape, but this
    Protocol only requires attribute presence and type, not the enforcement
    mechanism a given implementation uses -- the same structural-typing seam
    every prior sibling bundle Protocol establishes.
    """

    @property
    def generation_attempts(self) -> GenerationAttemptRepository: ...

    @property
    def analyst_outputs(self) -> AnalystOutputRepository: ...

    @property
    def verification_results(self) -> VerificationResultRepository: ...
