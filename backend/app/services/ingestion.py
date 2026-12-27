"""Ingestion use cases (Phase 3A; ADR-0009).

Each use case here stores exactly one kind of already-validated domain
record through its matching repository Protocol, after passing the
synthetic-data attestation gate defined below. Domain validation itself
(field types, ``SafeText``, timestamp shape, referential rules) already
happened when the caller constructed the ``ObservedEvent``/``EvidenceItem``/
``SyntheticEntity`` -- these use cases never re-validate or re-derive
domain fields, only gate provenance and persist.
"""

from app.repositories.interfaces import (
    EntityRepository,
    EvidenceRepository,
    ObservedEventRepository,
)
from app.schemas.entities import SyntheticEntity
from app.schemas.enums import ProvenanceOrigin
from app.schemas.evidence import EvidenceItem
from app.schemas.provenance import Provenance
from app.schemas.records import ObservedEvent
from app.services.commands import (
    IngestEvidenceItemCommand,
    IngestObservedEventCommand,
    IngestSyntheticEntityCommand,
)
from app.services.errors import SyntheticDataViolationError


def _check_synthetic_provenance(provenance: Provenance) -> None:
    """Attestation gate shared by every ingestion use case.

    ``Provenance``'s own validator already couples ``origin_type ==
    SYNTHETIC_GENERATOR`` with a required ``generation_metadata``, so
    checking ``origin_type`` alone is structurally sufficient; the explicit
    ``generation_metadata is None`` check is kept here anyway so the
    rejection reason names both conditions this gate is documented to
    require, rather than relying on a coupling defined in another module.

    See ``app.services.errors.SyntheticDataViolationError`` for why this is
    an attestation, not a verification, of synthetic origin.
    """
    if provenance.origin_type != ProvenanceOrigin.SYNTHETIC_GENERATOR or (
        provenance.generation_metadata is None
    ):
        raise SyntheticDataViolationError(
            "Ingestion requires provenance.origin_type == "
            "ProvenanceOrigin.SYNTHETIC_GENERATOR with a populated "
            "generation_metadata (generator name, version, seed, "
            "generated_at). This attests the payload claims a named "
            "generator run; it does not verify the content is genuinely "
            "synthetic."
        )


class IngestObservedEvent:
    """Stores a validated ``ObservedEvent`` via ``ObservedEventRepository``,
    after the synthetic-data attestation gate."""

    def __init__(self, observed_events: ObservedEventRepository) -> None:
        self._observed_events = observed_events

    async def execute(self, command: IngestObservedEventCommand) -> ObservedEvent:
        _check_synthetic_provenance(command.event.provenance)
        await self._observed_events.add(command.event)
        return command.event


class IngestEvidenceItem:
    """Stores a validated ``EvidenceItem`` via ``EvidenceRepository``, after
    the synthetic-data attestation gate."""

    def __init__(self, evidence: EvidenceRepository) -> None:
        self._evidence = evidence

    async def execute(self, command: IngestEvidenceItemCommand) -> EvidenceItem:
        _check_synthetic_provenance(command.item.provenance)
        await self._evidence.add(command.item)
        return command.item


class IngestSyntheticEntity:
    """Stores a validated ``SyntheticEntity`` via ``EntityRepository``,
    after the synthetic-data attestation gate."""

    def __init__(self, entities: EntityRepository) -> None:
        self._entities = entities

    async def execute(self, command: IngestSyntheticEntityCommand) -> SyntheticEntity:
        _check_synthetic_provenance(command.entity.provenance)
        await self._entities.add(command.entity)
        return command.entity
