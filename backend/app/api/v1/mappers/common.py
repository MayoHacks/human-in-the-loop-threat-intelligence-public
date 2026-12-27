"""Mappers for the shared nested provenance/generation-metadata DTOs."""

from app.api.v1.schemas.common import (
    GenerationMetadataRequest,
    GenerationMetadataResponse,
    ProvenanceRequest,
    ProvenanceResponse,
)
from app.schemas.provenance import GenerationMetadata, Provenance


def generation_metadata_request_to_domain(
    request: GenerationMetadataRequest,
) -> GenerationMetadata:
    return GenerationMetadata(
        generator_name=request.generator_name,
        generator_version=request.generator_version,
        seed=request.seed,
        generated_at=request.generated_at,
    )


def provenance_request_to_domain(request: ProvenanceRequest) -> Provenance:
    generation_metadata = (
        generation_metadata_request_to_domain(request.generation_metadata)
        if request.generation_metadata is not None
        else None
    )
    return Provenance(
        source_system=request.source_system,
        source_id=request.source_id,
        retrieved_or_ingested_at=request.retrieved_or_ingested_at,
        transformation_chain=list(request.transformation_chain),
        origin_type=request.origin_type,
        generation_metadata=generation_metadata,
    )


def generation_metadata_to_response(
    metadata: GenerationMetadata,
) -> GenerationMetadataResponse:
    return GenerationMetadataResponse(
        generator_name=metadata.generator_name,
        generator_version=metadata.generator_version,
        seed=metadata.seed,
        generated_at=metadata.generated_at,
    )


def provenance_to_response(provenance: Provenance) -> ProvenanceResponse:
    generation_metadata = (
        generation_metadata_to_response(provenance.generation_metadata)
        if provenance.generation_metadata is not None
        else None
    )
    return ProvenanceResponse(
        source_system=provenance.source_system,
        source_id=provenance.source_id,
        retrieved_or_ingested_at=provenance.retrieved_or_ingested_at,
        transformation_chain=list(provenance.transformation_chain),
        is_synthetic=provenance.is_synthetic,
        origin_type=provenance.origin_type,
        generation_metadata=generation_metadata,
    )
