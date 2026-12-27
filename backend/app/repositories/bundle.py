"""A structural seam between concrete repository bundles (Phase 3B; ADR-0009).

``app.adapters.memory.InMemoryRepositoryBundle`` (Phase 3A) and
``app.adapters.postgres.unit_of_work.PostgresRepositoryBundle`` (Phase 3B)
each expose the same six attribute names, one per repository Protocol in
``app.repositories.interfaces``. Declaring that shape once, here, as a
``Protocol`` lets ``app.api.v1.deps.get_repository_bundle`` be typed against
this module instead of a specific concrete bundle class -- both existing
bundle classes already satisfy it structurally, with zero inheritance or
other coupling to this module required.
"""

from typing import Protocol

from app.repositories.interfaces import (
    AssessmentRepository,
    AuditRepository,
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
    ReviewRepository,
)


class RepositoryBundle(Protocol):
    """One instance of each of the six repository Protocols.

    Read-only by convention (callers read `.observed_events`, `.evidence`,
    etc. and never reassign them); a frozen dataclass is the expected
    concrete shape, but this Protocol only requires attribute presence and
    type, not the enforcement mechanism a given implementation uses.
    """

    @property
    def observed_events(self) -> ObservedEventRepository: ...

    @property
    def evidence(self) -> EvidenceRepository: ...

    @property
    def entities(self) -> EntityRepository: ...

    @property
    def assessments(self) -> AssessmentRepository: ...

    @property
    def reviews(self) -> ReviewRepository: ...

    @property
    def audit(self) -> AuditRepository: ...
