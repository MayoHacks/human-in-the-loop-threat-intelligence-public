from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import ProvenanceOrigin
from app.schemas.validators import UtcDatetime


class GenerationMetadata(BaseModel):
    """Identifies the deterministic generator run that produced a record."""

    model_config = ConfigDict(frozen=True)

    generator_name: str
    generator_version: str
    seed: int
    generated_at: UtcDatetime


class Provenance(BaseModel):
    """Origin and transformation history attached to every domain record.

    Embedded in every domain record so that no downstream consumer can
    construct one without stating where the data came from and whether it
    is synthetic. ``origin_type`` distinguishes generator-produced records
    (Phase 1) from future ingested-source records (Phase 2+); when the
    origin is the synthetic generator, ``generation_metadata`` is required
    so every synthetic record traces back to a generator name, version,
    seed, and generation timestamp.
    """

    model_config = ConfigDict(frozen=True)

    source_system: str
    source_id: str
    retrieved_or_ingested_at: UtcDatetime
    transformation_chain: list[str] = Field(default_factory=list)
    is_synthetic: Literal[True] = True
    origin_type: ProvenanceOrigin = ProvenanceOrigin.INGESTED_SOURCE
    generation_metadata: GenerationMetadata | None = None

    @model_validator(mode="after")
    def _check_generation_metadata_matches_origin(self) -> Self:
        is_generator_origin = self.origin_type == ProvenanceOrigin.SYNTHETIC_GENERATOR
        has_metadata = self.generation_metadata is not None
        if is_generator_origin and not has_metadata:
            raise ValueError(
                "generation_metadata is required when origin_type is synthetic_generator"
            )
        if not is_generator_origin and has_metadata:
            raise ValueError(
                "generation_metadata must be omitted unless origin_type is synthetic_generator"
            )
        return self
