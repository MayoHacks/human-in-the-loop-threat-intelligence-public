import pytest
from pydantic import ValidationError

from app.schemas import ReviewStatus
from tests.unit.schemas.factories import (
    make_assessment,
    make_audit_event,
    make_confidence,
    make_entity,
    make_evidence_item,
    make_human_review,
    make_observed_event,
    make_provenance,
    make_source_record,
    make_uncertainty,
)


def test_provenance_constructs() -> None:
    assert make_provenance().is_synthetic is True


def test_entity_constructs() -> None:
    assert make_entity().is_synthetic is True


def test_source_record_constructs() -> None:
    assert make_source_record().is_synthetic is True


def test_observed_event_constructs() -> None:
    assert make_observed_event().is_synthetic is True


def test_evidence_item_constructs() -> None:
    assert make_evidence_item().is_synthetic is True


def test_confidence_statement_constructs() -> None:
    assert make_confidence().score == 0.5


def test_uncertainty_statement_constructs() -> None:
    assert make_uncertainty().level.value == "moderate"


def test_assessment_constructs() -> None:
    assert make_assessment().is_synthetic is True


def test_human_review_constructs() -> None:
    assert make_human_review().decision == ReviewStatus.APPROVED


def test_audit_event_constructs() -> None:
    assert make_audit_event().is_synthetic is True


@pytest.mark.parametrize(
    "factory",
    [
        make_provenance,
        make_entity,
        make_source_record,
        make_observed_event,
        make_evidence_item,
        make_confidence,
        make_uncertainty,
        make_assessment,
        make_human_review,
        make_audit_event,
    ],
)
def test_frozen_models_reject_mutation(factory: object) -> None:
    instance = factory()  # type: ignore[operator]
    field_name = next(iter(type(instance).model_fields))
    with pytest.raises(ValidationError):
        setattr(instance, field_name, getattr(instance, field_name))


def test_human_review_rejects_pending_decision() -> None:
    with pytest.raises(ValidationError):
        make_human_review(decision=ReviewStatus.PENDING)
