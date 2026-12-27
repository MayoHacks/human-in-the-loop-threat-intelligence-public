# 0001. Use a single monorepo for backend, frontend, and docs

## Status

Accepted

## Context

The project has three cohesive parts that evolve together: a Python
backend (ingestion, validation, retrieval, scoring, review, audit), a
React/TypeScript analyst dashboard, and architecture/governance
documentation. This is a small academic capstone with a single
developer/small team, not an organization with independently released
services.

## Decision

Use one git repository (`human-in-the-loop-threat-intelligence`) containing
`backend/`, `frontend/`, `docs/`, and `infra/` as top-level directories,
rather than separate repositories per component.

## Consequences

- Schema-contract changes (Pydantic models on the backend, TypeScript types
  on the frontend) can be made atomically in a single pull request.
- CI can run backend and frontend checks together and reference each other
  in the same workflow file.
- The whole project is reviewable and demoable from one clone, which
  matters for an academic portfolio piece.
- If the project ever needs independent versioning/release cadences per
  component, this decision would need to be revisited — not expected during
  the capstone's lifetime.
