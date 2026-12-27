"""Round-trip tests for the review-lifecycle mappers."""

from uuid import uuid4

from app.api.v1.mappers.reviews import (
    complete_review_request_to_command,
    human_review_to_response,
    start_review_request_to_command,
    submit_for_review_request_to_command,
)
from app.api.v1.schemas.assessments import (
    ConfidenceRequest,
    RevisedAssessmentRequest,
    UncertaintyRequest,
)
from app.api.v1.schemas.common import ProvenanceRequest
from app.api.v1.schemas.reviews import (
    CompleteReviewRequest,
    HumanReviewResponse,
    StartReviewRequest,
    SubmitForReviewRequest,
)
from app.schemas.enums import ReviewStatus, RiskTier, UncertaintyLevel
from app.services.commands import (
    CompleteAssessmentReviewCommand,
    StartAssessmentReviewCommand,
    SubmitAssessmentForReviewCommand,
)
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment, make_human_review


def test_submit_for_review_request_to_command_direct_field_mapping() -> None:
    assessment_id = uuid4()
    request = SubmitForReviewRequest(
        assessment_id=assessment_id, submitted_by="analyst-1", actor_type="human"
    )

    command = submit_for_review_request_to_command(request)

    assert command == SubmitAssessmentForReviewCommand(
        assessment_id=assessment_id, submitted_by="analyst-1", actor_type="human"
    )


def test_submit_for_review_request_default_actor_type() -> None:
    request = SubmitForReviewRequest(assessment_id=uuid4(), submitted_by="system")

    command = submit_for_review_request_to_command(request)

    assert command.actor_type == "system"


def test_start_review_request_to_command_direct_field_mapping() -> None:
    assessment_id = uuid4()
    request = StartReviewRequest(assessment_id=assessment_id, reviewer_id="analyst-1")

    command = start_review_request_to_command(request)

    assert command == StartAssessmentReviewCommand(
        assessment_id=assessment_id, reviewer_id="analyst-1"
    )


def test_complete_review_request_to_command_without_revised_assessment() -> None:
    assessment_id = uuid4()
    request = CompleteReviewRequest(
        assessment_id=assessment_id,
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Consistent with the available evidence.",
    )

    command = complete_review_request_to_command(request)

    assert command == CompleteAssessmentReviewCommand(
        assessment_id=assessment_id,
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Consistent with the available evidence.",
        revised_assessment=None,
        escalation_reason=None,
    )


def test_complete_review_request_to_command_with_revised_assessment() -> None:
    assessment_id = uuid4()
    revised_id = uuid4()
    revised_request = RevisedAssessmentRequest(
        assessment_id=revised_id,
        risk_score=0.4,
        risk_tier=RiskTier.MODERATE,
        confidence=ConfidenceRequest(score=0.5, basis="Fixture basis."),
        uncertainty=UncertaintyRequest(
            level=UncertaintyLevel.MODERATE, rationale="Fixture rationale."
        ),
        narrative="Analyst-clarified narrative.",
        generated_at=SAMPLE_TIME,
        model_version="0.1.0",
        provenance=ProvenanceRequest(
            source_system="test-fixture",
            source_id="fixture-1",
            retrieved_or_ingested_at=SAMPLE_TIME,
        ),
    )
    request = CompleteReviewRequest(
        assessment_id=assessment_id,
        reviewer_id="analyst-1",
        decision=ReviewStatus.MODIFIED,
        rationale="Adjusted narrative for clarity.",
        revised_assessment=revised_request,
    )

    command = complete_review_request_to_command(request)

    assert command.revised_assessment is not None
    assert command.revised_assessment.assessment_id == revised_id
    assert command.revised_assessment.narrative == "Analyst-clarified narrative."


def test_complete_review_request_to_command_with_escalation_reason() -> None:
    request = CompleteReviewRequest(
        assessment_id=uuid4(),
        reviewer_id="analyst-1",
        decision=ReviewStatus.ESCALATED,
        rationale="Needs senior review.",
        escalation_reason="Ambiguous adversarial affiliation.",
    )

    command = complete_review_request_to_command(request)

    assert command.escalation_reason == "Ambiguous adversarial affiliation."


def test_human_review_to_response_exposes_exactly_intended_fields_without_revision() -> None:
    review = make_human_review()

    response = human_review_to_response(review)

    assert isinstance(response, HumanReviewResponse)
    assert set(type(response).model_fields) == {
        "review_id",
        "assessment_id",
        "reviewer_id",
        "decision",
        "rationale",
        "reviewed_at",
        "revised_assessment",
        "escalation_reason",
        "is_synthetic",
        "reviewed_packet_id",
    }
    assert response.review_id == review.review_id
    assert response.assessment_id == review.assessment_id
    assert response.reviewer_id == review.reviewer_id
    assert response.decision == review.decision
    assert response.rationale == review.rationale
    assert response.reviewed_at == review.reviewed_at
    assert response.revised_assessment is None
    assert response.escalation_reason is None
    assert response.is_synthetic == review.is_synthetic
    assert response.reviewed_packet_id is None


def test_complete_review_request_to_command_threads_reviewed_packet_id() -> None:
    packet_id = uuid4()
    request = CompleteReviewRequest(
        assessment_id=uuid4(),
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Consistent with the available evidence.",
        reviewed_packet_id=packet_id,
    )

    command = complete_review_request_to_command(request)

    assert command.reviewed_packet_id == packet_id


def test_complete_review_request_to_command_omitted_reviewed_packet_id_is_none() -> None:
    request = CompleteReviewRequest(
        assessment_id=uuid4(),
        reviewer_id="analyst-1",
        decision=ReviewStatus.APPROVED,
        rationale="Consistent with the available evidence.",
    )

    command = complete_review_request_to_command(request)

    assert command.reviewed_packet_id is None


def test_human_review_to_response_threads_reviewed_packet_id_when_set() -> None:
    packet_id = uuid4()
    review = make_human_review(reviewed_packet_id=packet_id)

    response = human_review_to_response(review)

    assert response.reviewed_packet_id == packet_id


def test_human_review_to_response_threads_reviewed_packet_id_when_none() -> None:
    review = make_human_review(reviewed_packet_id=None)

    response = human_review_to_response(review)

    assert response.reviewed_packet_id is None


def test_human_review_to_response_includes_mapped_revised_assessment() -> None:
    revised = make_assessment()
    review = make_human_review(
        decision=ReviewStatus.MODIFIED,
        rationale="Adjusted narrative for clarity.",
        revised_assessment=revised,
    )

    response = human_review_to_response(review)

    assert response.revised_assessment is not None
    assert response.revised_assessment.assessment_id == revised.assessment_id
    assert not isinstance(response.revised_assessment, type(revised))
