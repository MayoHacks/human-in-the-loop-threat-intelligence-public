from datetime import timedelta
from uuid import uuid4

import pytest

from app.adapters.memory import InMemoryRepositoryBundle
from app.repositories.errors import DuplicateIdentifierError
from app.schemas.enums import ReviewStatus
from tests.unit.schemas.factories import SAMPLE_TIME, make_human_review


async def test_add_then_list_for_assessment_round_trips(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assessment_id = uuid4()
    review = make_human_review(assessment_id=assessment_id)
    await bundle.reviews.add(review)

    fetched = await bundle.reviews.list_for_assessment(assessment_id)

    assert fetched == [review]


async def test_list_for_assessment_returns_empty_list_when_no_matches(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assert await bundle.reviews.list_for_assessment(uuid4()) == []


async def test_add_duplicate_raises_duplicate_identifier(
    bundle: InMemoryRepositoryBundle,
) -> None:
    review = make_human_review()
    await bundle.reviews.add(review)

    with pytest.raises(DuplicateIdentifierError):
        await bundle.reviews.add(make_human_review(review_id=review.review_id))


async def test_list_for_assessment_orders_by_reviewed_at_then_review_id(
    bundle: InMemoryRepositoryBundle,
) -> None:
    # Only one *terminal* (APPROVED/MODIFIED/REJECTED) HumanReview may exist
    # per assessment_id (uq_human_reviews_one_terminal_per_assessment, Task
    # 9C) -- ESCALATED rows are outside that index's predicate and remain
    # unconstrained, so the early/middle rows here are ESCALATED and only
    # the late row is terminal, keeping three legal rows for one
    # assessment_id while still exercising (reviewed_at, review_id)
    # ordering.
    assessment_id = uuid4()
    early = make_human_review(
        assessment_id=assessment_id,
        reviewed_at=SAMPLE_TIME,
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Fixture escalation reason (early).",
    )
    middle = make_human_review(
        assessment_id=assessment_id,
        reviewed_at=SAMPLE_TIME + timedelta(days=1),
        decision=ReviewStatus.ESCALATED,
        escalation_reason="Fixture escalation reason (middle).",
    )
    late = make_human_review(
        assessment_id=assessment_id, reviewed_at=SAMPLE_TIME + timedelta(days=2)
    )

    # Insert deliberately out of order.
    await bundle.reviews.add(late)
    await bundle.reviews.add(early)
    await bundle.reviews.add(middle)

    fetched = await bundle.reviews.list_for_assessment(assessment_id)

    assert [item.review_id for item in fetched] == [
        early.review_id,
        middle.review_id,
        late.review_id,
    ]


async def test_list_for_assessment_returns_a_list_isolated_from_the_store(
    bundle: InMemoryRepositoryBundle,
) -> None:
    assessment_id = uuid4()
    review = make_human_review(assessment_id=assessment_id)
    await bundle.reviews.add(review)

    fetched = await bundle.reviews.list_for_assessment(assessment_id)
    fetched.append(make_human_review(assessment_id=assessment_id))

    refetched = await bundle.reviews.list_for_assessment(assessment_id)
    assert len(refetched) == 1
    assert refetched[0].review_id == review.review_id
