# Open Questions

Tracked decisions that are either already made (recorded here for
visibility) or still pending. Do not silently resolve a pending item —
promote it to an ADR when it's decided.

## Resolved (2026-07-18)

- **Docker.** Docker Compose remains the target dev environment. Docker
  Desktop is not yet installed on the primary development machine; its
  install is a prerequisite task before the Postgres/ingestion persistence
  phase (see the 2026-07-19 phase-numbering note below), not before
  Sprint 0.
- **Data scope.** Fully synthetic for now; a real public dataset may be
  considered later but requires a new ADR first (see
  `docs/safety-and-scope.md`).
- **License.** MIT. See the repository-root `LICENSE` file.
- **GitHub remote.** A private GitHub repository will be created under the
  MayoHacks account after the first commit.
- **Python project layout.** Single root-level `pyproject.toml` (not split
  per-package), since only `backend/` contains Python code so far.

## Resolved (2026-07-19)

- **Synthetic-data generator design.** Entity name pools, fictional
  geography, and the event-category taxonomy are implemented in
  `backend/synthetic_data/generators/`. See
  `docs/adr/0005-provenance-origin-and-generation-metadata.md` (provenance
  model) and `docs/adr/0006-fictional-tactical-operational-scenario-theme.md`
  (scenario theming and its mandatory boundaries, also reflected in
  `docs/safety-and-scope.md`).
- **Phase-numbering clarification.** "Phase 2" in this project's current
  phase plan is deterministic assessment, human review, and audit (see
  `docs/adr/0007-deterministic-scoring-and-review-workflow.md`) and
  explicitly excludes database/persistence work. Earlier references to
  "Phase 2 (Postgres/ingestion)" in this document and in
  `docs/adr/0004-audit-immutability-approach.md` predate that numbering and
  refer to whatever later phase takes on persistence -- they have been
  reworded above to "a later persistence phase" rather than a specific
  phase number.

## Resolved (2026-07-20)

- **Phase 3 split into 3A and 3B.** Phase 3 previously had no positive
  definition; it was referred to only as "the persistence phase" in
  `docs/architecture.md` and ADR-0007. It is now split: **Phase 3A** is the
  application/API layer (application services, repository protocols,
  in-memory adapters, FastAPI, typed transport schemas, dependency
  injection, application and API tests), and **Phase 3B** is persistence
  (PostgreSQL, SQLAlchemy, Alembic, Docker Compose, persistent adapters,
  transaction boundaries, database integration tests). Earlier references
  equating "Phase 3" with persistence now mean Phase 3B specifically. See
  `docs/adr/0009-phase-3-split-application-layer-before-persistence.md`.
- **Canonical phase-to-scope mapping.** `docs/roadmap.md` is now the single
  source of truth for what each phase covers; the latest applicable ADR
  governs architectural rationale. This closes the recurring drift that
  required the 2026-07-19 renumbering note below, which had to be applied
  because phase meaning lived only in scattered prose.
- **Authentication timing.** Authentication/authorization is deferred beyond
  Phase 3A and remains scoped to the dashboard phase (see the pending item
  below). ADR-0009 records the accepted residual risks — notably that
  `reviewer_id` is caller-supplied and unverified once an API exists — and
  the bounded-exposure condition that makes the deferral acceptable.

## Resolved (2026-07-21)

- **Database-level audit-immutability mechanism.** Resolved as a trigger,
  not a restricted Postgres role: a `BEFORE UPDATE OR DELETE FOR EACH ROW`
  trigger and a `BEFORE TRUNCATE FOR EACH STATEMENT` trigger on
  `audit_events`, both calling one PL/pgSQL function that unconditionally
  raises, installed by the Phase 3B Alembic migration
  `f67b4e782d5f_audit_immutability.py`. A restricted role was considered and
  explicitly not required, since the trigger rejects the mutation
  regardless of which role issues it (verified directly against a
  superuser connection). This closes ADR-0004's deferral. See
  `docs/adr/0010-database-audit-immutability-enforcement.md`.

## Resolved (2026-07-27)

- **Deterministic retrieval similarity method.** Resolved as a
  deterministic, dependency-free, in-process BM25-style lexical ranker
  with fixed and documented `k1`/`b` constants (pure Python, stdlib
  `re`/`math`/`hashlib` only — no new third-party dependency introduced),
  rejected TF-IDF/cosine similarity and simple keyword overlap as less
  suited to a fully inspectable, hand-pinned-fixture-verifiable ranking
  formula. This closes the item previously tracked below as pending.
  Implemented in Task 5A-3 (`backend/app/retrieval/lexical.py`). See
  `docs/adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md`.

## Resolved (2026-08-06)

- **Phase 5A task-completion status.** All seven Phase 5A tasks (5A-1,
  5A-2A, 5A-2B, 5A-3, 5A-4A, 5A-4B, 5A-5) are now implemented; pending
  review — closing the gap this file previously left open (the
  2026-07-27 entry above still described Task 5A-3 as "not yet started"
  after it had, in fact, already been implemented). This is a
  documentation-currency correction only; it does not itself constitute
  review, and does not claim production readiness, accreditation, or
  operational deployment for any Phase 5A component. See
  `docs/roadmap.md`'s Phase 5A section and
  `docs/adr/0013-define-phase-5a-evidence-retrieval-and-explanation.md`'s
  Status section.

## Resolved (2026-08-16)

- **Phase 6 task-completion status.** All six Phase 6 tasks (6A–6F) are
  implemented and merged to `main` (PR #9); post-merge verification
  passed 2026-08-16; ADR-0014 is Accepted. This is a documentation-currency
  correction, mirroring the 2026-08-06 entry above — it does not itself
  constitute production readiness, accreditation, or operational
  deployment for any Phase 6 component. See `docs/roadmap.md`'s Phase 6
  section and
  `docs/adr/0014-define-phase-6-constrained-agentic-analyst-and-deterministic-verification.md`'s
  Status section.
- **Task 6G / Phase 7 relationship.** ADR-0014's "Evaluation-truth
  isolation" section named a seventh task, Task 6G (an
  `app/analyst_evaluation/` benchmark package), that was not implemented
  as part of Phase 6. That scope was intentionally carried forward,
  redesigned, and versioned as **Phase 7** under ADR-0015 — Phase 6's
  implemented 6A–6F scope was completed and accepted; this is not a
  Phase 6 incompleteness. Superseded by ADR-0015.

## Resolved (2026-08-21)

- **Phase 7 task-completion status.** All six Phase 7 tasks (7A–7F) are
  implemented; ADR-0015 is Accepted. This is a documentation-currency
  correction, mirroring the 2026-08-06 and 2026-08-16 entries above — it
  does not itself constitute production readiness, accreditation, or
  operational deployment for any Phase 7 component. See
  `docs/roadmap.md`'s Phase 7 section and
  `docs/adr/0015-define-phase-7-analyst-evaluation-benchmarking-and-reproducibility.md`'s
  Status section.
- **Task 7D's `id_factory` scheme.** Resolved as plain `uuid4` in
  `backend/scripts/run_analyst_benchmark.py` — the same production-shaped
  identity assignment `AnalystAgent`'s other real callers already use.
  ADR-0015 D4 explicitly treats any case-derived alternative as a
  non-blocking manifest-readability nicety, never the mechanism the
  deterministic result-hash equality guarantee depends on (the hash
  excludes every minted id regardless), so no case-derived scheme was
  required.
- **Task 7D/7F benchmark CLI flag naming.** Resolved as `--seed` (default
  `DEFAULT_SEED`, non-negative integer) and `--compare-anthropic`
  (boolean, opt-in) on `run_analyst_benchmark.py` — no other flag exists.
- **Task 7C's metric labels in `AnalystBenchmarkManifest.metrics`.**
  Resolved as the thirteen metric keys themselves (e.g.
  `groundedness_rate`, `generation_latency_ms_p95`) used directly as the
  manifest's machine-readable dictionary keys; no separate human-readable
  display-label mapping was introduced, since none of Phase 7's consumers
  (CLI stdout, the comparison artifact) needed one.

## Resolved (2026-08-21, Phase 8 planning)

- **Human-authority target object.** Resolved as `Assessment`, via the
  existing Phase 2 `HumanReview` — not `HumanReviewPacket`, and not a new
  aggregate. A dedicated planning session found the roadmap's "human
  feedback module" intent already substantially implemented since Phase 2;
  `HumanReviewPacket` was deliberately made read-only by an earlier
  architecture-review correction (Task 5A-4B) and remains so. See
  `docs/adr/0016-define-phase-8-human-review-provenance-and-authority-
  boundary.md` D1–D3.
- **Duplicate decision aggregate.** Resolved as rejected. Phase 8 does not
  create `HumanReviewDecision`/`OperatorDecision`/`ReviewDispositionRecord`
  or any equivalent second decision aggregate — see ADR-0016 D5.
- **`reviewed_packet_id` provenance strategy.** Resolved as one additive,
  optional field on the existing `HumanReview` (never a new aggregate),
  plus a fresh-read widening on `GetHumanReviewPacket` to close a
  build-time-snapshot staleness gap. See ADR-0016 D6–D8.
- **Analyst/verifier gating of human review.** Resolved as: no gating,
  ever. A human may act on an `Assessment`/`HumanReviewPacket` regardless
  of analyst-narrative or verification state. See ADR-0016 D14.
- **HTTP mutation-surface strategy for Phase 8.** Resolved as: widen the
  existing, pre-Phase-4B `POST /assessments/{id}/reviews` route with the
  new optional field; no new mutating HTTP route is authorized, and this
  is not a reversal of the GET-only convention for new work. See
  ADR-0016 D16.
- **CLI scope for Phase 8.** Resolved as `backend/scripts/
  complete_review.py` only; `start_review.py`/`submit_for_review.py` are
  explicitly deferred, not required Phase 8 scope. See ADR-0016 D17.
- **Automatic learning/retraining from human feedback.** Resolved as: not
  in Phase 8, or implied by it. Human feedback is recorded, never
  automatically learned from, by this phase. See ADR-0016 D22.

## Resolved (2026-08-23, Phase 8 closeout)

- **Phase 8 task-completion status.** Tasks 8B/8D/8E/8F are now
  implemented (Task 8C's standalone scope was absorbed into the combined
  Task 8B, per ADR-0016's "Decision" section amendment); ADR-0016 is
  Accepted. This is a documentation-currency correction, mirroring the
  2026-08-06, 2026-08-16, and 2026-08-21 entries above — it does not itself
  constitute production readiness, accreditation, or operational
  deployment for any Phase 8 component. See `docs/roadmap.md`'s Phase 8
  section and
  `docs/adr/0016-define-phase-8-human-review-provenance-and-authority-
  boundary.md`'s Status section.

## Resolved (2026-08-26, Phase 9 closeout)

- **Phase 9 task-completion status.** All four Phase 9 tasks (9A–9D) are
  now implemented; ADR-0017 is Accepted. This is a documentation-currency
  correction, mirroring the 2026-08-06, 2026-08-16, 2026-08-21, and
  2026-08-23 entries above — it does not itself constitute production
  readiness, accreditation, or operational deployment for any Phase 9
  component. See `docs/roadmap.md`'s Phase 9 section and
  `docs/adr/0017-define-phase-9-audit-hardening-and-integrity-enforcement.md`'s
  Status section.
- **`human_reviews` database-level append-only enforcement.** Resolved by
  Task 9B: the same PL/pgSQL trigger pattern already installed on
  `audit_events`/`generation_attempts`/`verification_results`/
  `model_lifecycle_events` now also covers `human_reviews`
  (`a7c3f9b1e6d4_human_reviews_immutability.py`). See ADR-0017 D1.
- **Pre-existing concurrent-finalization race on `human_reviews`.**
  Resolved by Task 9C via a partial unique index,
  `uq_human_reviews_one_terminal_per_assessment`
  (`0cc3638bdbaa_human_reviews_terminal_uniqueness.py`), scoped to
  terminal decisions only. See ADR-0017 D2 and the existing ADR-0016 D13
  pointer to it.

## Resolved (2026-08-29, Phase 10 planning)

- **Phase 10 dashboard architecture and browser trust boundary.** Resolved
  by ADR-0018: React + TypeScript + Vite (Next.js rejected for scope, not
  suitability); a two-terminal local topology (FastAPI on `:8000`, Vite on
  `:5173`); a hard read-only-first sequence (Tasks 10B–10D) before any
  gated mutation UI (Task 10E, `APPROVED`/`REJECTED`/`ESCALATED` only,
  `MODIFIED` deferred); no new dashboard-specific backend DTO approved for
  the MVP. See `docs/adr/0018-define-phase-10-dashboard-architecture-and-
  browser-trust-boundary.md`.
- **ADR-0009 authentication-trigger resolution for Phase 10.** Resolved as:
  the trigger is formally activated (Phase 10 is the dashboard phase), and
  a local-only, read-only dashboard (Tasks 10B–10D) may proceed without
  implementing authentication as an explicit, bounded decision — not a
  permanent resolution, and not an allowance for Task 10E's mutation
  surface without its own re-confirmed acceptance at that time. See
  ADR-0018 D4.
- **Reviewer-identity presentation in the dashboard.** Resolved as:
  `reviewer_id` stays caller-supplied and unauthenticated, exactly as
  ADR-0009 originally accepted; the UI must never present it as an
  authenticated or verified identity. No reviewer-identity schema/service
  redesign occurs in Phase 10. See ADR-0018 D5.
- **Future local-development CORS policy.** Resolved as: a narrow,
  non-wildcard allow-list (`http://127.0.0.1:5173`,
  `http://localhost:5173` only), `allow_credentials = False`, methods/
  headers restricted to what implementation analysis proves necessary —
  approved for Task 10B's own implementation and dedicated test, not
  implemented by Task 10A. See ADR-0018 D9.
- **CSRF / blind cross-origin request residual risk.** Resolved as a
  nuanced acceptance, not a blanket "does not apply" claim: classic
  cookie-based CSRF is not the primary threat (no cookie session exists or
  is proposed), but CORS does not universally prevent a blind cross-origin
  request from being sent, so residual risk around unauthenticated
  mutation endpoints is accepted only for the local-development threat
  model this ADR scopes — one reason the mutation UI stays a separate,
  later-gated task. UUID path identifiers are explicitly not an
  authentication boundary. See ADR-0018 D10.
- **Axe-based accessibility tooling.** Resolved as a locked requirement:
  the Phase 10 frontend test stack must integrate axe-based automated
  component accessibility checks with vitest/Testing Library. The exact
  package is deferred to whichever task first sets up the frontend test
  stack (Task 10B), not deferred to Task 10F. See ADR-0018 D15.

## Pending

- Real authentication/authorization mechanism beyond Phase 10's bounded
  read-only allowance — required before the API/dashboard is exposed
  beyond the developer's machine, before Task 10E's mutation scope exceeds
  the explicitly accepted local-only model, before `reviewer_id` is
  presented as authenticated, or before user/role-specific authorization
  is introduced (see ADR-0009, reaffirmed by ADR-0016 D12/ADR-0017 D8, and
  restated for Phase 10 by ADR-0018 D20).
- **`asyncpg`/SQLAlchemy constraint-name extraction shape (Task 9C).** Task
  9C's constraint-aware error translation relies on direct-attribute
  access on the wrapped `asyncpg`-specific exception to identify which
  unique index fired. This shape should be revalidated if `asyncpg`/
  SQLAlchemy versions are upgraded materially — not a known defect today,
  but a narrow forward-looking check tied to that concrete future trigger.
- **Task 10E's exact reviewer-identity UI treatment, if scope changes.**
  ADR-0018 D5 fixes the baseline (plain self-reported text field, explicit
  non-authenticated disclosure copy); if a future session widens Task
  10E's scope beyond that baseline, the exact treatment is not yet
  designed.
- **MSW (Mock Service Worker) adoption for frontend tests.** ADR-0018 D18
  records it as optional, adopted only if it materially improves
  API-client/component test quality — not yet decided either way.
- A smaller MODIFY field-diff view over the existing `revised_assessment`
  mechanism (ADR-0016 D10) remains explicitly out of scope for the Phase
  10 MVP (ADR-0018 D7, D22) — not yet designed for any future task.
