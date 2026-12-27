from datetime import timedelta
from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError, RecordNotFoundError
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


async def test_add_then_get_round_trips(bundle: InMemoryRepositoryBundle) -> None:
    assessment = make_assessment()
    await bundle.assessments.add(assessment)

    fetched = await bundle.assessments.get(assessment.assessment_id)

    assert fetched == assessment


async def test_get_missing_raises_record_not_found(bundle: InMemoryRepositoryBundle) -> None:
    with pytest.raises(RecordNotFoundError):
        await bundle.assessments.get(uuid4())


async def test_add_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assessment = make_assessment()
    await bundle.assessments.add(assessment)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.assessments.add(make_assessment(assessment_id=assessment.assessment_id))


async def test_list_orders_by_generated_at_then_assessment_id(
    bundle: InMemoryRepositoryBundle,
) -> None:
    early = make_assessment(generated_at=SAMPLE_TIME)
    middle = make_assessment(generated_at=SAMPLE_TIME + timedelta(days=1))
    late = make_assessment(generated_at=SAMPLE_TIME + timedelta(days=2))

    # Insert deliberately out of order.
    await bundle.assessments.add(late)
    await bundle.assessments.add(early)
    await bundle.assessments.add(middle)

    fetched = await bundle.assessments.list()

    assert [item.assessment_id for item in fetched] == [
        early.assessment_id,
        middle.assessment_id,
        late.assessment_id,
    ]


async def test_get_returns_a_copy_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assessment = make_assessment(subject_entity_ids=[uuid4()], evidence_ids=[uuid4()])
    await bundle.assessments.add(assessment)

    fetched = await bundle.assessments.get(assessment.assessment_id)
    fetched.subject_entity_ids.append(uuid4())
    fetched.evidence_ids.append(uuid4())
    fetched.information_gaps.append("tampered")
    fetched.provenance.transformation_chain.append("tampered")

    refetched = await bundle.assessments.get(assessment.assessment_id)
    assert refetched.subject_entity_ids == assessment.subject_entity_ids
    assert refetched.evidence_ids == assessment.evidence_ids
    assert refetched.information_gaps == assessment.information_gaps
    assert refetched.provenance.transformation_chain == assessment.provenance.transformation_chain
