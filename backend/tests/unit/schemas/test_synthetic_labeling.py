import pytest
from pydantic import ValidationError

from tests.unit.schemas.factories import (
    make_assessment,
    make_audit_event,
    make_entity,
    make_evidence_item,
    make_human_review,
    make_observed_event,
    make_provenance,
    make_source_record,
)


@pytest.mark.parametrize(
    "factory",
    [
        make_provenance,
        make_entity,
        make_source_record,
        make_observed_event,
        make_evidence_item,
        make_assessment,
        make_human_review,
        make_audit_event,
    ],
)
def test_is_synthetic_false_is_rejected(factory: object) -> None:
    with pytest.raises(ValidationError):
        factory(is_synthetic=False)  # type: ignore[operator]


@pytest.mark.parametrize(
    "factory",
    [
        make_provenance,
        make_entity,
        make_source_record,
        make_observed_event,
        make_evidence_item,
        make_assessment,
        make_human_review,
        make_audit_event,
    ],
)
def test_is_synthetic_defaults_true(factory: object) -> None:
    assert factory().is_synthetic is True  # type: ignore[operator]
