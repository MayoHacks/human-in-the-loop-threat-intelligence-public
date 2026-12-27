"""Round-trip tests for the assessment mappers."""

from uuid import uuid4

from app.api.v1.mappers.assessments import (
    assessment_to_detail_response,
    assessment_to_summary_response,
    confidence_request_to_domain,
    confidence_to_response,
    create_assessment_request_to_command,
    revised_assessment_request_to_domain,
    risk_factor_request_to_domain,
    risk_factor_to_response,
    uncertainty_request_to_domain,
    uncertainty_to_response,
)
from app.api.v1.schemas.assessments import (
    AssessmentDetailResponse,
    AssessmentSummaryResponse,
    ConfidenceRequest,
    ConfidenceResponse,
    CreateAssessmentRequest,
    RevisedAssessmentRequest,
    RiskFactorRequest,
    RiskFactorResponse,
    UncertaintyRequest,
    UncertaintyResponse,
)
from app.api.v1.schemas.common import ProvenanceRequest
from app.schemas.assessment import ConfidenceStatement, RiskFactor, UncertaintyStatement
from app.schemas.enums import RiskTier, UncertaintyLevel
from app.schemas.provenance import Provenance
from app.services.commands import CreateAssessmentFromEventCommand
from tests.unit.schemas.factories import SAMPLE_TIME, make_assessment


def test_create_assessment_request_to_command_direct_field_mapping() -> None:
    event_id = uuid4()
    request = CreateAssessmentRequest(source_event_id=event_id, actor="custom-actor")

    command = create_assessment_request_to_command(request)

    assert command == CreateAssessmentFromEventCommand(
        source_event_id=event_id, actor="custom-actor"
    )


def test_create_assessment_request_default_actor() -> None:
    request = CreateAssessmentRequest(source_event_id=uuid4())

    command = create_assessment_request_to_command(request)

    assert command.actor == "rule-based-risk-model"


def test_risk_factor_request_to_domain_round_trip() -> None:
    evidence_id = uuid4()
    request = RiskFactorRequest(
        description="Fixture factor.",
        weight=0.5,
        supporting_evidence_ids=[evidence_id],
    )

    domain = risk_factor_request_to_domain(request)

    assert domain == RiskFactor(
        description="Fixture factor.", weight=0.5, supporting_evidence_ids=[evidence_id]
    )


def test_confidence_request_to_domain_round_trip() -> None:
    request = ConfidenceRequest(score=0.6, basis="Fixture basis.")

    domain = confidence_request_to_domain(request)

    assert domain == ConfidenceStatement(score=0.6, basis="Fixture basis.")


def test_uncertainty_request_to_domain_round_trip() -> None:
    request = UncertaintyRequest(
        level=UncertaintyLevel.MODERATE,
        lower_bound=0.1,
        upper_bound=0.9,
        rationale="Fixture rationale.",
    )

    domain = uncertainty_request_to_domain(request)

    assert domain == UncertaintyStatement(
        level=UncertaintyLevel.MODERATE,
        lower_bound=0.1,
        upper_bound=0.9,
        rationale="Fixture rationale.",
    )


def test_revised_assessment_request_to_domain_produces_equal_valued_record() -> None:
    assessment_id = uuid4()
    request = RevisedAssessmentRequest(
        assessment_id=assessment_id,
        risk_score=0.4,
        risk_tier=RiskTier.MODERATE,
        confidence=ConfidenceRequest(score=0.5, basis="Fixture basis."),
        uncertainty=UncertaintyRequest(
            level=UncertaintyLevel.MODERATE, rationale="Fixture rationale."
        ),
        narrative="Fixture narrative.",
        generated_at=SAMPLE_TIME,
        model_version="0.1.0",
        provenance=ProvenanceRequest(
            source_system="test-fixture",
            source_id="fixture-1",
            retrieved_or_ingested_at=SAMPLE_TIME,
        ),
    )

    domain = revised_assessment_request_to_domain(request)

    expected = make_assessment(assessment_id=assessment_id)
    assert domain == expected


def test_assessment_to_summary_response_exposes_exactly_intended_fields() -> None:
    assessment = make_assessment()

    response = assessment_to_summary_response(assessment)

    assert isinstance(response, AssessmentSummaryResponse)
    assert set(type(response).model_fields) == {
        "assessment_id",
        "risk_score",
        "risk_tier",
        "review_status",
        "human_approved",
        "is_synthetic",
        "generated_at",
        "model_version",
    }
    assert response.assessment_id == assessment.assessment_id
    assert response.risk_score == assessment.risk_score
    assert response.risk_tier == assessment.risk_tier
    assert response.review_status == assessment.review_status
    assert response.human_approved == assessment.human_approved
    assert response.is_synthetic == assessment.is_synthetic


def test_assessment_to_detail_response_exposes_exactly_intended_fields() -> None:
    assessment = make_assessment(
        risk_factors=[RiskFactor(description="Fixture factor.", weight=0.5)],
        information_gaps=["Fixture gap."],
    )

    response = assessment_to_detail_response(assessment)

    assert isinstance(response, AssessmentDetailResponse)
    assert set(type(response).model_fields) == {
        "assessment_id",
        "risk_score",
        "risk_tier",
        "review_status",
        "human_approved",
        "is_synthetic",
        "generated_at",
        "model_version",
        "risk_factors",
        "confidence",
        "uncertainty",
        "narrative",
        "information_gaps",
        "evidence_ids",
        "subject_entity_ids",
        "provenance",
    }
    assert response.narrative == assessment.narrative
    assert response.information_gaps == list(assessment.information_gaps)
    assert len(response.risk_factors) == 1
    assert not isinstance(response.provenance, Provenance)


def test_risk_factor_and_confidence_and_uncertainty_to_response_round_trip() -> None:
    factor = RiskFactor(description="Fixture factor.", weight=0.5)
    confidence = ConfidenceStatement(score=0.5, basis="Fixture basis.")
    uncertainty = UncertaintyStatement(level=UncertaintyLevel.LOW, rationale="Fixture rationale.")

    factor_response = risk_factor_to_response(factor)
    confidence_response = confidence_to_response(confidence)
    uncertainty_response = uncertainty_to_response(uncertainty)

    assert isinstance(factor_response, RiskFactorResponse)
    assert factor_response.description == factor.description
    assert isinstance(confidence_response, ConfidenceResponse)
    assert confidence_response.score == confidence.score
    assert isinstance(uncertainty_response, UncertaintyResponse)
    assert uncertainty_response.level == uncertainty.level
