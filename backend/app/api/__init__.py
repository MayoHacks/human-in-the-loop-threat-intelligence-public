"""HTTP API package (Phase 3A; ADR-0009).

Versioned beneath ``app.api.v1`` so a future breaking API revision can be
added as ``app.api.v2`` without disturbing this one. No FastAPI application,
router, or dependency-injection wiring lives here yet -- see
``docs/roadmap.md`` (Phase 3A) for what a later task adds.
"""
