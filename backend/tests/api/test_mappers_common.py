"""Round-trip tests for the shared provenance/generation-metadata mappers."""

from datetime import UTC, datetime
from uuid import uuid4

from app.api.v1.mappers.common import (
    generation_metadata_request_to_domain,
    generation_metadata_to_response,
    provenance_request_to_domain,
    provenance_to_response,
)
from app.api.v1.schemas.common import (
    GenerationMetadataRequest,
    GenerationMetadataResponse,
    ProvenanceRequest,
    ProvenanceResponse,
)
from app.schemas.enums import ProvenanceOrigin
from app.schemas.provenance import GenerationMetadata, Provenance

SAMPLE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def test_generation_metadata_request_to_domain_produces_equal_valued_record() -> None:
    request = GenerationMetadataRequest(
        generator_name="operation-tabletop-generator",
        generator_version="0.1.0",
        seed=42,
        generated_at=SAMPLE_TIME,
    )

    domain = generation_metadata_request_to_domain(request)

    assert domain == GenerationMetadata(
        generator_name="operation-tabletop-generator",
        generator_version="0.1.0",
        seed=42,
        generated_at=SAMPLE_TIME,
    )


def test_provenance_request_to_domain_ingested_source() -> None:
    request = ProvenanceRequest(
        source_system="test-fixture",
        source_id=str(uuid4()),
        retrieved_or_ingested_at=SAMPLE_TIME,
        transformation_chain=["normalize"],
    )

    domain = provenance_request_to_domain(request)

    assert domain == Provenance(
        source_system=request.source_system,
        source_id=request.source_id,
        retrieved_or_ingested_at=SAMPLE_TIME,
        transformation_chain=["normalize"],
    )
    assert domain.origin_type == ProvenanceOrigin.INGESTED_SOURCE
    assert domain.generation_metadata is None


def test_provenance_request_to_domain_synthetic_generator() -> None:
    request = ProvenanceRequest(
        source_system="operation-tabletop-generator",
        source_id="fixture-1",
        retrieved_or_ingested_at=SAMPLE_TIME,
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadataRequest(
            generator_name="operation-tabletop-generator",
            generator_version="0.1.0",
            seed=42,
            generated_at=SAMPLE_TIME,
        ),
    )

    domain = provenance_request_to_domain(request)

    assert domain.origin_type == ProvenanceOrigin.SYNTHETIC_GENERATOR
    assert domain.generation_metadata == GenerationMetadata(
        generator_name="operation-tabletop-generator",
        generator_version="0.1.0",
        seed=42,
        generated_at=SAMPLE_TIME,
    )


def test_provenance_to_response_exposes_exactly_intended_fields() -> None:
    provenance = Provenance(
        source_system="test-fixture",
        source_id="fixture-1",
        retrieved_or_ingested_at=SAMPLE_TIME,
        transformation_chain=["normalize"],
    )

    response = provenance_to_response(provenance)

    assert isinstance(response, ProvenanceResponse)
    assert set(type(response).model_fields) == {
        "source_system",
        "source_id",
        "retrieved_or_ingested_at",
        "transformation_chain",
        "is_synthetic",
        "origin_type",
        "generation_metadata",
    }
    assert response.source_system == provenance.source_system
    assert response.source_id == provenance.source_id
    assert response.retrieved_or_ingested_at == provenance.retrieved_or_ingested_at
    assert response.transformation_chain == provenance.transformation_chain
    assert response.is_synthetic == provenance.is_synthetic
    assert response.origin_type == provenance.origin_type
    assert response.generation_metadata is None


def test_generation_metadata_to_response_round_trip() -> None:
    metadata = GenerationMetadata(
        generator_name="operation-tabletop-generator",
        generator_version="0.1.0",
        seed=42,
        generated_at=SAMPLE_TIME,
    )

    response = generation_metadata_to_response(metadata)

    assert isinstance(response, GenerationMetadataResponse)
    assert response.generator_name == metadata.generator_name
    assert response.generator_version == metadata.generator_version
    assert response.seed == metadata.seed
    assert response.generated_at == metadata.generated_at
