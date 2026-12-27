"""Shared nested API DTOs: provenance and generation metadata.

Mirrors the shape of ``app.schemas.provenance.Provenance`` and
``app.schemas.provenance.GenerationMetadata`` without subclassing or
importing either -- see the package docstring
(``app.api.v1.schemas.__init__``) for the hard separation rule. Field types
here are plain primitives (``datetime`` rather than
``app.schemas.validators.UtcDatetime``, ``str`` rather than ``SafeText``);
the domain's UTC and safe-text checks run when a mapper in
``app.api.v1.mappers`` constructs the real domain object, not at the DTO
boundary.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import ProvenanceOrigin


class GenerationMetadataRequest(BaseModel):
    """Identifies the deterministic generator run that produced a record
    being ingested. Required whenever the paired ``ProvenanceRequest.
    origin_type`` is ``ProvenanceOrigin.SYNTHETIC_GENERATOR`` -- enforced by
    ``Provenance``'s own model validator when the mapper constructs it, not
    re-declared here."""

    model_config = ConfigDict(frozen=True)

    generator_name: str
    generator_version: str
    seed: int
    generated_at: datetime


class ProvenanceRequest(BaseModel):
    """Caller-supplied provenance for an ingested record. ``is_synthetic``
    is deliberately absent -- the domain ``Provenance`` model fixes it to
    ``True`` unconditionally, so there is nothing for a caller to assert."""

    model_config = ConfigDict(frozen=True)

    source_system: str
    source_id: str
    retrieved_or_ingested_at: datetime
    transformation_chain: list[str] = Field(default_factory=list)
    origin_type: ProvenanceOrigin = ProvenanceOrigin.INGESTED_SOURCE
    generation_metadata: GenerationMetadataRequest | None = None


class GenerationMetadataResponse(BaseModel):
    """Response-side mirror of ``GenerationMetadataRequest``."""

    model_config = ConfigDict(frozen=True)

    generator_name: str
    generator_version: str
    seed: int
    generated_at: datetime


class ProvenanceResponse(BaseModel):
    """Response-side mirror of a stored ``Provenance``, including
    ``is_synthetic`` -- exposed to the caller because it is a
    safety-relevant signal (every Phase 3A record is synthetic by
    construction), not an internal implementation detail."""

    model_config = ConfigDict(frozen=True)

    source_system: str
    source_id: str
    retrieved_or_ingested_at: datetime
    transformation_chain: list[str]
    is_synthetic: bool
    origin_type: ProvenanceOrigin
    generation_metadata: GenerationMetadataResponse | None = None
