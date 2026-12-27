"""Mappers between assessment API v1 DTOs and domain records / commands."""

from typing import Any

from app.api.v1.mappers.common import provenance_request_to_domain, provenance_to_response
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
from app.schemas.assessment import Assessment, ConfidenceStatement, RiskFactor, UncertaintyStatement
from app.services.commands import CreateAssessmentFromEventCommand


def create_assessment_request_to_command(
    request: CreateAssessmentRequest,
) -> CreateAssessmentFromEventCommand:
    return CreateAssessmentFromEventCommand(
        source_event_id=request.source_event_id,
        actor=request.actor,
    )


def risk_factor_request_to_domain(request: RiskFactorRequest) -> RiskFactor:
    return RiskFactor(
        description=request.description,
        weight=request.weight,
        supporting_evidence_ids=list(request.supporting_evidence_ids),
    )


def confidence_request_to_domain(request: ConfidenceRequest) -> ConfidenceStatement:
    return ConfidenceStatement(score=request.score, basis=request.basis)


def uncertainty_request_to_domain(request: UncertaintyRequest) -> UncertaintyStatement:
    return UncertaintyStatement(
        level=request.level,
        lower_bound=request.lower_bound,
        upper_bound=request.upper_bound,
        rationale=request.rationale,
    )


def revised_assessment_request_to_domain(request: RevisedAssessmentRequest) -> Assessment:
    """Builds a full, already-scored domain ``Assessment`` from a caller's
    ``RevisedAssessmentRequest``. Every domain validator (risk_tier/
    risk_score consistency, ``SafeText``, UTC checks) runs here."""
    fields: dict[str, Any] = {
        "subject_entity_ids": list(request.subject_entity_ids),
        "evidence_ids": list(request.evidence_ids),
        "risk_score": request.risk_score,
        "risk_tier": request.risk_tier,
        "risk_factors": [risk_factor_request_to_domain(rf) for rf in request.risk_factors],
        "confidence": confidence_request_to_domain(request.confidence),
        "uncertainty": uncertainty_request_to_domain(request.uncertainty),
        "narrative": request.narrative,
        "information_gaps": list(request.information_gaps),
        "generated_at": request.generated_at,
        "model_version": request.model_version,
        "provenance": provenance_request_to_domain(request.provenance),
    }
    if request.assessment_id is not None:
        fields["assessment_id"] = request.assessment_id
    return Assessment(**fields)


def risk_factor_to_response(factor: RiskFactor) -> RiskFactorResponse:
    return RiskFactorResponse(
        description=factor.description,
        weight=factor.weight,
        supporting_evidence_ids=list(factor.supporting_evidence_ids),
    )


def confidence_to_response(confidence: ConfidenceStatement) -> ConfidenceResponse:
    return ConfidenceResponse(score=confidence.score, basis=confidence.basis)


def uncertainty_to_response(uncertainty: UncertaintyStatement) -> UncertaintyResponse:
    return UncertaintyResponse(
        level=uncertainty.level,
        lower_bound=uncertainty.lower_bound,
        upper_bound=uncertainty.upper_bound,
        rationale=uncertainty.rationale,
    )


def assessment_to_summary_response(assessment: Assessment) -> AssessmentSummaryResponse:
    return AssessmentSummaryResponse(
        assessment_id=assessment.assessment_id,
        risk_score=assessment.risk_score,
        risk_tier=assessment.risk_tier,
        review_status=assessment.review_status,
        human_approved=assessment.human_approved,
        is_synthetic=assessment.is_synthetic,
        generated_at=assessment.generated_at,
        model_version=assessment.model_version,
    )


def assessment_to_detail_response(assessment: Assessment) -> AssessmentDetailResponse:
    return AssessmentDetailResponse(
        assessment_id=assessment.assessment_id,
        risk_score=assessment.risk_score,
        risk_tier=assessment.risk_tier,
        review_status=assessment.review_status,
        human_approved=assessment.human_approved,
        is_synthetic=assessment.is_synthetic,
        generated_at=assessment.generated_at,
        model_version=assessment.model_version,
        risk_factors=[risk_factor_to_response(rf) for rf in assessment.risk_factors],
        confidence=confidence_to_response(assessment.confidence),
        uncertainty=uncertainty_to_response(assessment.uncertainty),
        narrative=assessment.narrative,
        information_gaps=list(assessment.information_gaps),
        evidence_ids=list(assessment.evidence_ids),
        subject_entity_ids=list(assessment.subject_entity_ids),
        provenance=provenance_to_response(assessment.provenance),
    )
