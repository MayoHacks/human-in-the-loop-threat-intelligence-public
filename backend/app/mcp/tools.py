"""Bounded tool handlers for the six-tool ADR-0020 D5 MCP surface (Phase 13
Task 13C).

Owns exactly what the Task 13C implementation brief assigns to this module: the
six tool handlers themselves, existing-service invocation
(``service.execute(...)``), and MCP output mapping (``app.mcp.schemas``).
Every handler here receives an already-validated input payload and an
already fully-constructed application-service instance -- opening a
repository/unit-of-work, resolving the repository backend, and
constructing the service are ``app.mcp.server``'s composition-root
responsibility, never this module's (dependency direction is strictly
one-way, ``server.py -> tools.py``; this module never imports
``app.mcp.server``).

This module never imports ``app.adapters``, ``app.db.engine``, a
session-factory *builder* (``build_async_engine``/``build_session_factory``
live in ``app.db.engine``, not here), or the third-party ``mcp``/
``mcp_types`` packages (enforced by ``backend/tests/unit/mcp/
test_mcp_sdk_import_isolation.py``, which restricts that SDK to
``app/mcp/server.py``/``backend/scripts/run_mcp_server.py`` only). The one
infrastructure exception ADR-0020 D4 authorizes,
``app.db.readiness.check_postgres_connectivity``, is imported directly (it
takes an already-built ``async_sessionmaker`` value, never a builder
function or a raw engine).

``get_human_review_disposition`` imports ``ListAssessmentReviews`` through
the approved package-root export (``from app.services import
ListAssessmentReviews``, per the Task 13C implementation brief) -- never
``app.services.reviews`` directly. No module under ``app/mcp/`` ever
imports ``CompleteAssessmentReview``, ``app.review.workflow``, or
``app.orchestration.pipeline`` (ADR-0020 D6); this file does not, and the
existing ``backend/tests/unit/mcp/test_human_authority_import_boundary.py``
sweep (unchanged, still passing) is the permanent regression proof.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.readiness import check_postgres_connectivity
from app.mcp.schemas import (
    AssessmentOutput,
    AssessmentSummaryOutput,
    AuditEventOutput,
    GetAssessmentInput,
    GetAuditHistoryInput,
    GetHumanReviewDispositionInput,
    GetReviewPacketInput,
    HumanReviewOutput,
    ListAssessmentsInput,
    ReviewPacketOutput,
    SystemReadinessOutput,
    assessment_to_mcp_output,
    assessment_to_mcp_summary_output,
    audit_event_to_mcp_output,
    human_review_to_mcp_output,
    review_packet_to_mcp_output,
)
from app.services import ListAssessmentReviews
from app.services.assessments import GetAssessment, ListAssessments
from app.services.audit import GetAssessmentAuditHistory
from app.services.review_packet import GetHumanReviewPacket


async def get_system_readiness(
    session_factory: async_sessionmaker[AsyncSession] | None,
) -> SystemReadinessOutput:
    """Task 13B's original handler, moved here unchanged in behavior:
    memory backend (``session_factory is None``) is always ``"ready"``;
    postgres backend runs ``check_postgres_connectivity`` and independently
    catches ANY failure in its own boundary -- a connectivity failure is a
    normal, successful ``{"status": "not_ready"}`` result, never an error,
    and never inherits the HTTP route's own sanitization."""
    if session_factory is None:
        return SystemReadinessOutput(status="ready")
    try:
        await check_postgres_connectivity(session_factory)
    except Exception:
        return SystemReadinessOutput(status="not_ready")
    return SystemReadinessOutput(status="ready")


async def get_assessment(service: GetAssessment, payload: GetAssessmentInput) -> AssessmentOutput:
    """Task 13B's original handler, moved here unchanged in behavior: the
    ONLY application-service call this tool may make is
    ``GetAssessment.execute`` -- never a repository or adapter call of its
    own. Lets ``RecordNotFoundError`` propagate unchanged; the caller
    (``app.mcp.server._dispatch_tool_call``) maps it to the bounded
    ``record_not_found`` code."""
    assessment = await service.execute(payload.assessment_id)
    return assessment_to_mcp_output(assessment)


async def list_assessments(
    service: ListAssessments, payload: ListAssessmentsInput
) -> list[AssessmentSummaryOutput]:
    """``ListAssessments.execute()`` itself has no pagination parameter and
    returns every stored assessment, in that service's own order; this
    tool applies ``payload.limit`` as a bound AFTER the call, truncating
    the already-ordered result -- the underlying read is unbounded before
    truncation (ADR-0020 D5's documented tradeoff, not silently hidden)."""
    results = await service.execute()
    bounded = results[: payload.limit]
    return [assessment_to_mcp_summary_output(assessment) for assessment in bounded]


async def get_audit_history(
    service: GetAssessmentAuditHistory, payload: GetAuditHistoryInput
) -> list[AuditEventOutput]:
    """Read-only: never appends an ``AuditEvent`` (ADR-0020 D7). An
    assessment with no recorded audit events yields an empty list, never a
    ``record_not_found`` error."""
    events = await service.execute(payload.assessment_id)
    return [audit_event_to_mcp_output(event) for event in events]


async def get_human_review_disposition(
    service: ListAssessmentReviews, payload: GetHumanReviewDispositionInput
) -> list[HumanReviewOutput]:
    """Returns the FULL, existing ``HumanReview`` history -- never
    ``current_disposition()``, never a synthetic/computed live decision
    (ADR-0020 D6). An assessment with no reviews yet yields an empty list,
    never a ``record_not_found`` error."""
    reviews = await service.execute(payload.assessment_id)
    return [human_review_to_mcp_output(review) for review in reviews]


async def get_review_packet(
    service: GetHumanReviewPacket, payload: GetReviewPacketInput
) -> ReviewPacketOutput:
    """Resolves the latest packet for ``payload.assessment_id`` via
    ``execute_for_assessment`` (propagating ``RecordNotFoundError``
    unchanged when none has been built yet), then separately resolves
    ``current_human_review`` via ``get_current_review`` -- the packet's own
    ``decision``/``reviewer_id``/``rationale``/``decided_at`` fields stay a
    frozen, build-time snapshot; only ``current_human_review`` is freshly
    resolved ``HumanReview`` visibility (per the Task 13C implementation
    brief's packet/current-review distinction)."""
    packet, claims, citations, links, analyst_composition, availability = (
        await service.execute_for_assessment(payload.assessment_id)
    )
    current_human_review = await service.get_current_review(payload.assessment_id)
    return review_packet_to_mcp_output(
        packet, claims, citations, links, analyst_composition, availability, current_human_review
    )
