"""Mappers between API v1 DTOs (``app.api.v1.schemas``) and the
domain/application layers (Phase 3A; ADR-0009).

Every function here is a plain, explicit, total mapping in one of two
directions:

- request DTO -> application command (``app.services.commands``) or, where
  a command wraps one directly, the domain record itself.
- domain or application-result object -> response DTO.

No mapping logic lives anywhere else -- not on a DTO, not on a domain
model. Domain records are always constructed through their normal pydantic
constructor (never ``model_construct()``), so ``SafeText``, the UTC check,
and every model validator still run.
"""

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
from app.api.v1.mappers.audit import audit_event_to_response
from app.api.v1.mappers.common import (
    generation_metadata_request_to_domain,
    generation_metadata_to_response,
    provenance_request_to_domain,
    provenance_to_response,
)
from app.api.v1.mappers.errors import to_error_response
from app.api.v1.mappers.ingestion import (
    evidence_item_request_to_command,
    evidence_item_request_to_domain,
    evidence_item_to_response,
    observed_event_request_to_command,
    observed_event_request_to_domain,
    observed_event_to_response,
    synthetic_entity_request_to_command,
    synthetic_entity_request_to_domain,
    synthetic_entity_to_response,
)
from app.api.v1.mappers.reviews import (
    complete_review_request_to_command,
    human_review_to_response,
    start_review_request_to_command,
    submit_for_review_request_to_command,
)

__all__ = [
    "assessment_to_detail_response",
    "assessment_to_summary_response",
    "audit_event_to_response",
    "complete_review_request_to_command",
    "confidence_request_to_domain",
    "confidence_to_response",
    "create_assessment_request_to_command",
    "evidence_item_request_to_command",
    "evidence_item_request_to_domain",
    "evidence_item_to_response",
    "generation_metadata_request_to_domain",
    "generation_metadata_to_response",
    "human_review_to_response",
    "observed_event_request_to_command",
    "observed_event_request_to_domain",
    "observed_event_to_response",
    "provenance_request_to_domain",
    "provenance_to_response",
    "revised_assessment_request_to_domain",
    "risk_factor_request_to_domain",
    "risk_factor_to_response",
    "start_review_request_to_command",
    "submit_for_review_request_to_command",
    "synthetic_entity_request_to_command",
    "synthetic_entity_request_to_domain",
    "synthetic_entity_to_response",
    "to_error_response",
    "uncertainty_request_to_domain",
    "uncertainty_to_response",
]
