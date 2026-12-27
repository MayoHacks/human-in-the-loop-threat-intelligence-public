"""API v1 transport DTOs (Phase 3A; ADR-0009).

These are HTTP-facing request/response models, kept structurally distinct
from the frozen domain models in ``app.schemas`` and from the application
command objects in ``app.services.commands``. Conversion between the two
layers happens exclusively in ``app.api.v1.mappers`` -- no DTO module
performs domain construction, validation, or business logic itself.

**Hard separation rule.** No domain model from ``app.schemas`` may appear
in any request or response DTO defined here -- not as a field type, not
nested inside another DTO, and not as a base class. Response DTOs are
composed only from other API DTOs and primitive types. No DTO subclasses a
domain model. This keeps the transport contract free to evolve (e.g. adding
an HTTP-only field, changing a JSON shape) without that change silently
propagating into -- or being constrained by -- the frozen domain models
Phase 1/2 already ships and tests independently.

**Deliberate, bounded exception: enum reuse.** DTOs in this package *do*
reuse the domain ``StrEnum`` value vocabularies from ``app.schemas.enums``
directly (``RiskTier``, ``UncertaintyLevel``, ``ReviewStatus``,
``AuditAction``, ``EventCategory``, ``EvidenceType``,
``EvidenceReliability``, ``CorroborationStatus``, ``EntityType``,
``AffiliationStance``, ``SourceFormat``, ``ProvenanceOrigin``). This is a
conscious tradeoff, not an oversight:

- These enums are stable *value vocabularies*, not models -- they carry no
  behavior, no mutable state, and no domain invariant of their own beyond
  "one of these named values." Mirroring each one with a second,
  API-private enum would create a second name for the same concept with no
  behavioral difference, and a silent drift surface of its own (the two
  enums' member sets could diverge without either side asserting it).
- The tradeoff this accepts: adding a new member to a domain enum in
  ``app.schemas.enums`` changes the API's contract (a new valid value
  becomes serializable/deserializable at the HTTP boundary) with no
  compile-time signal at the API layer -- mypy will not flag it, because
  the DTO's field type is the same enum object either way. Any such
  addition should be treated as an API-contract change and reviewed as
  one, even though nothing under ``app.api`` needs to change syntactically
  to accommodate it.
- This exception covers enums only. It never extends to a ``BaseModel``
  from ``app.schemas`` -- those must always be mapped, never reused inline.
"""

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
from app.api.v1.schemas.audit import AuditEventResponse
from app.api.v1.schemas.common import (
    GenerationMetadataRequest,
    GenerationMetadataResponse,
    ProvenanceRequest,
    ProvenanceResponse,
)
from app.api.v1.schemas.errors import ErrorResponse
from app.api.v1.schemas.ingestion import (
    EvidenceItemResponse,
    IngestEvidenceItemRequest,
    IngestObservedEventRequest,
    IngestSyntheticEntityRequest,
    ObservedEventResponse,
    SyntheticEntityResponse,
)
from app.api.v1.schemas.reviews import (
    CompleteReviewRequest,
    HumanReviewResponse,
    StartReviewRequest,
    SubmitForReviewRequest,
)

__all__ = [
    "AssessmentDetailResponse",
    "AssessmentSummaryResponse",
    "AuditEventResponse",
    "CompleteReviewRequest",
    "ConfidenceRequest",
    "ConfidenceResponse",
    "CreateAssessmentRequest",
    "ErrorResponse",
    "EvidenceItemResponse",
    "GenerationMetadataRequest",
    "GenerationMetadataResponse",
    "HumanReviewResponse",
    "IngestEvidenceItemRequest",
    "IngestObservedEventRequest",
    "IngestSyntheticEntityRequest",
    "ObservedEventResponse",
    "ProvenanceRequest",
    "ProvenanceResponse",
    "RevisedAssessmentRequest",
    "RiskFactorRequest",
    "RiskFactorResponse",
    "StartReviewRequest",
    "SubmitForReviewRequest",
    "SyntheticEntityResponse",
    "UncertaintyRequest",
    "UncertaintyResponse",
]
