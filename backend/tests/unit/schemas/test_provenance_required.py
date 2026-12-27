import pytest
from pydantic import ValidationError

from app.schemas import GenerationMetadata, ProvenanceOrigin
from tests.unit.schemas.factories import (
    SAMPLE_TIME,
    make_assessment,
    make_entity,
    make_evidence_item,
    make_generator_provenance,
    make_observed_event,
    make_provenance,
    make_source_record,
)


def test_entity_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        make_entity(provenance=None)


def test_source_record_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        make_source_record(provenance=None)


def test_observed_event_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        make_observed_event(provenance=None)


def test_evidence_item_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        make_evidence_item(provenance=None)


def test_assessment_requires_provenance() -> None:
    with pytest.raises(ValidationError):
        make_assessment(provenance=None)


def test_synthetic_generator_origin_requires_generation_metadata() -> None:
    with pytest.raises(ValidationError):
        make_provenance(origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR, generation_metadata=None)


def test_ingested_source_origin_forbids_generation_metadata() -> None:
    metadata = GenerationMetadata(
        generator_name="operation-tabletop-generator",
        generator_version="0.1.0",
        seed=1,
        generated_at=SAMPLE_TIME,
    )
    with pytest.raises(ValidationError):
        make_provenance(origin_type=ProvenanceOrigin.INGESTED_SOURCE, generation_metadata=metadata)


def test_generator_provenance_factory_is_valid() -> None:
    provenance = make_generator_provenance()
    assert provenance.origin_type == ProvenanceOrigin.SYNTHETIC_GENERATOR
    assert provenance.generation_metadata is not None
