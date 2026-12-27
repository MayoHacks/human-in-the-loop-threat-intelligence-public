# 0002. Build a modular monolith, not microservices

## Status

Accepted. One Consequences bullet is partially superseded by ADR-0009
(2026-07-20) — the phase bound on container orchestration only; the decision
itself stands.

## Context

The system has many conceptually distinct responsibilities (ingestion,
validation, enrichment, retrieval, scoring, explainability, orchestration,
review, audit, versioning). It would be possible to implement each as an
independent networked service. The project must also stay runnable on a
single local development machine, and Docker is not yet installed on the
primary development machine (see `docs/open-questions.md`).

## Decision

Implement all backend responsibilities as separate Python packages under
`backend/app/`, composed in-process within a single FastAPI application.
Communication between modules is via direct function calls and
dependency-injected interfaces (e.g., an abstract `Retriever`, an abstract
`RiskModel`), not network calls. The only real network boundary in the
system is backend-to-frontend REST/JSON.

Each module is still designed with an explicit responsibility, input
schema, output schema, and permission boundary (see `docs/architecture.md`
once written), so that splitting any module out into an independent service
or MCP server later is a refactor of its call site, not a redesign of its
contract.

## Consequences

- Sprint 0 through at least Phase 5 require no container orchestration,
  service discovery, or network-boundary error handling — this keeps the
  system runnable without Docker while that gap is being resolved.
  (Partially superseded 2026-07-20 by ADR-0009: the specific "Phase 5" bound
  no longer holds — Docker Compose arrives in Phase 3B. This decision's
  substance is unchanged: backend modules remain composed in-process with no
  network boundary between them, and a single local Postgres dev container
  is an environment dependency, not container orchestration or service
  discovery. See `docs/roadmap.md` for current phase scope.)
- Module boundaries are enforced by code organization and interface
  contracts, not by network isolation — this requires discipline (no
  reaching into another module's internals) but is checked in code review
  and, later, in tests that assert modules only call each other through
  their public interfaces.
- If a future phase (e.g., Phase 8 MCP integration) needs a module exposed
  as an independent process, that module's existing interface becomes the
  contract for the network boundary — no core domain rewrite needed.
