"""Aggregates the v1 API route modules under the ``/api/v1`` prefix
(Phase 3A; ADR-0009).

``/health`` is deliberately NOT included here -- it is a top-level
liveness route outside API versioning, wired directly onto the app by
``app.api.app.create_app`` from ``app.api.v1.routes.health``.
"""

from fastapi import APIRouter

from app.api.v1.routes import (
    analyst,
    assessments,
    audit,
    evaluation,
    events,
    evidence,
    evidence_bundles,
    explanations,
    models,
    network,
    network_labels,
    network_scan,
    retrieval_evaluation,
    review_packets,
    reviews,
    training_runs,
)

router = APIRouter(prefix="/api/v1")
router.include_router(events.router)
router.include_router(assessments.router)
router.include_router(reviews.router)
router.include_router(audit.router)
router.include_router(evaluation.router)
router.include_router(training_runs.router)
router.include_router(models.router)
# Phase 5A read-only routes (ADR-0013, Task 5A-5; decision W.5).
router.include_router(evidence.router)
router.include_router(evidence_bundles.router)
router.include_router(explanations.router)
router.include_router(review_packets.router)
router.include_router(retrieval_evaluation.router)
# Phase 6 read-only analyst routes (ADR-0014, Task 6E; D-API-CLI boundary).
router.include_router(analyst.router)
# Phase 18 read-only network routes (ADR-0018 amendment 2026-11-22, 18E).
router.include_router(network.router)
# Phase 19I device-name routes (ADR-0018 amendment, 19I): one read route and one write route.
router.include_router(network_labels.router)
# Phase 19 scan routes (ADR-0032, ADR-0018 amendment 19D). 404 unless the mode is active.
router.include_router(network_scan.router)
