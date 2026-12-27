# 0019. Define Phase 12: observability and operational hardening

## Status

Accepted. This ADR was reviewed for architecture, security, and test coverage as part of
Task 12A. It locks Phase 12's scope, non-goals, and architecture
constraints. Task 12A (this ADR, plus the companion
`docs/roadmap.md`/`docs/architecture.md`/`README.md` updates) is complete.
Tasks 12B (structured operational logging), 12C (HTTP request correlation
via the `X-Request-ID` header), and 12D (the `GET /ready` readiness
endpoint) are each implemented and each independently reviewed. Task 12E
(this closeout: documentation reconciliation across
`docs/roadmap.md`/`docs/architecture.md`/`README.md`/this ADR, plus
cumulative regression) is likewise complete.

**Phase 12 is merged to `main` via PR #20, post-merge verified, and
closed.** All five tasks (12A–12E) are implemented, independently
reviewed, and committed; the feature branch's pre-merge audit, the pull
request, the merge, and post-merge verification are all complete —
mirroring every phase from 6 onward.

## Context

Phase 11 (ADR-adjacent roadmap-reconciliation closeout; API contract
hardening) is merged to `main` via PR #19, post-merge verified, and closed.
A dedicated read-only discovery/planning session surveyed the system
afterward and mapped its current capability surface end to end: ingestion,
deterministic scoring, retrieval, explanation/claims, `HumanReviewPacket`
composition, the constrained agentic analyst, `HumanReview` (the system's
sole mutation surface), and the append-only audit trail, all behind a
30-path OpenAPI-pinned `/api/v1` contract and a predominantly read-only
React dashboard. That survey found the system's domain architecture
substantially closed out — no dangling predictor contract, unfinished
repository bundle, or undocumented domain gap — leaving cross-cutting
concerns and new external surfaces as the two realistic categories of
"next layer" work.

Three candidates were identified and compared: **MCP exposure** (the
roadmap's own long-standing, still-undefined "Later phases | MCP exposure"
placeholder), **local deployment/packaging hardening**, and
**observability/operational hardening**. MCP exposure — even scoped
read-only — was judged a genuine new trust boundary (a new class of
caller) requiring its own dedicated ADR before implementation, mirroring
how every previous trust-relevant phase (8, 9, 10) was gated behind its
own ADR; it is not defaulted into "next" merely because it is the only
named placeholder. Local deployment/packaging hardening was judged lower
architectural value given this project's own stated maturity ceiling (a
capstone/research prototype, never production-deployed) and carries a
nontrivial risk of accidental scope creep toward remote exposure.
Observability was judged the strongest candidate: the system currently has
zero structured logging, no HTTP request-correlation identifier, and no
readiness signal distinct from the existing liveness-only `GET /health`
(confirmed by direct inspection of `backend/app/api/app.py`,
`backend/app/api/v1/routes/health.py`, and `backend/app/config.py`) — a
real, currently undocumented gap that touches no trust boundary and needs
no new caller class, credential, or deployment-posture change.

This planning session's three required reviews
(architecture, security, test) each returned PASS on that objective and
task decomposition. The user approved the resulting objective before this
ADR was drafted.

**On the ADR-requirement question itself:** Phase 11 was closed without a
dedicated ADR, on the explicit condition that it introduced "no new
externally-callable surface, trust boundary, versioning strategy,
data-source boundary, or deployment model." Phase 12 does not satisfy that
same condition — it introduces one new externally-callable HTTP read
surface (`GET /ready`), plus cross-cutting HTTP middleware behavior
(request correlation) and a new operational-logging subsystem. Phase 7
(ADR-0015) is the closer precedent: a comparably non-trust-changing phase
that nonetheless received a full, dedicated ADR, because it introduced a
new package with its own permanent architectural constraints (the
evaluation/production isolation boundary) worth recording durably rather
than only in a roadmap paragraph. Phase 12's own permanent constraints —
operational logs are never the audit trail; a correlation id is never
domain state — are of the same durable, precedent-setting character.
**Decision: ADR REQUIRED**, not "conditional" or "deferred."

## Decision

Define **Phase 12 — Observability and Operational Hardening** as the next
roadmap phase after 11. Phase 12 introduces bounded local operational
visibility — structured application logging shared by FastAPI and CLI
execution paths, an HTTP request correlation identifier, and a `GET
/ready` readiness endpoint — while changing none of this project's
existing trust boundary, domain authority, deployment posture, mutation
surface, or operational scope.

### D1 — Phase purpose and local-only scope

Phase 12 exists to make the existing local-only system easier to debug and
reason about during development and demonstration — not to prepare it for
remote, public, or production exposure. Every Phase 12 capability operates
entirely within the same local, unauthenticated, loopback-bound trust
model ADR-0009 established and ADR-0018 D20 restated; nothing in Phase 12
authorizes binding beyond the developer's own machine.

### D2 — Operational logs are distinct from authoritative `AuditEvent` records

`AuditEvent`/`audit.record_event()` (ADR-0004; `backend/app/audit/`)
remains the sole authoritative, append-only record of governed domain
actions. Phase 12's structured operational logs are diagnostic/operational
material only — they must never replace, weaken, duplicate, or be treated
as satisfying `audit.record_event()`'s obligation for any state-changing
code path, and no log statement may contain what an `AuditEvent` is the
authoritative source for. This separation is a permanent architectural
constraint, not a Phase 12-only convention.

### D3 — Structured logging has no external sink or credential in Phase 12

Phase 12 logging writes to local process output only (stdout/stderr or an
equivalent local sink) shared by the FastAPI app and CLI scripts
(`backend/scripts/_shared.py`'s existing convention). No log-aggregation
service, log-shipping mechanism, or SaaS observability credential of any
kind is introduced. `ANTHROPIC_API_KEY` (the one existing secret in this
system, `backend/app/config.py`) and any raw provider response that
ADR-0014 already forbids persisting must never appear in a log line,
extending that ADR's existing discipline to this new surface.

### D4 — Correlation identifier is operational metadata, never identity/auth/provenance

A per-request correlation identifier exists solely to let one request's
log lines and response be correlated during debugging. It is never an
identity, authentication, or authorization signal; it is never
`reviewer_id` or any other actor field; and its presence or value implies
nothing about caller trust. This holds regardless of whether the value
originated server-side or from a caller-supplied header.

### D5 — Correlation IDs remain outside the pure domain layer

No correlation-identifier field may be introduced, solely because of Phase
12, to `Assessment`, `HumanReview`, `AuditEvent`, `Scenario`/`ObservedEvent`
domain objects, `EvidenceItem`/evidence-corpus schemas, `HumanReviewPacket`,
`AnalystOutput`, or any other domain entity under `app/schemas/`. Middleware
and logging may carry correlation context operationally (request-scoped
state, log records); the pure domain layer (`app/scoring`, `app/review`,
`app/audit`, `app/orchestration`, and every frozen Pydantic domain model)
must remain exactly as deterministic and correlation-id-free as ADR-0007
already requires it to be free of wall-clock reads.

### D6 — Inbound correlation values must be bounded and log-injection safe

If an inbound, caller-supplied correlation-id header is honored at all, it
must be validated against a strict, bounded format (restricted character
set, bounded length) before being logged or echoed back. CR/LF and other
control characters, excessive length, and any other malformed value must
never be trusted or logged verbatim — an invalid value is replaced with a
safely generated server value, never passed through. This is a concrete
regression-test obligation for whichever task implements it (12C), not
merely a design intent.

### D7 — Correlation response header is additive; no response-body change

The correlation identifier is surfaced as one additive HTTP response
header only. It never changes the shape of any existing response body,
never becomes a required or optional field on any DTO in
`app/api/v1/schemas/`, and never appears inside the existing error
envelope's `code`/`message`/`details` shape defined in `docs/api-v1.md`.
Task 12C's own design step chooses and records the one canonical header
name; this ADR locks the contract conceptually (additive, header-only,
sanitized) without pre-selecting that name.

### D8 — CORS policy does not widen as a side effect

Neither the correlation-id header nor the `/ready` route may widen
`backend/app/api/app.py`'s existing `_DASHBOARD_ORIGINS`/
`_DASHBOARD_ALLOWED_METHODS`/`_DASHBOARD_ALLOWED_HEADERS`/
`allow_credentials` CORS constants (ADR-0018 D9, amended by Task 10E.1–
10E.2). Each of 12C and 12D must include a regression test proving no such
widening occurred, mirroring Task 10E.2's own adjacent-scope regression
discipline (`backend/tests/api/test_cors_policy.py`).

### D9 — `/health` remains liveness-only

`GET /health` (`backend/app/api/v1/routes/health.py`) is unchanged by
Phase 12: it continues to report only that the process is running, with no
repository, clock, or service dependency of any kind.

### D10 — `/ready` represents application dependency readiness only

`GET /ready` (or a repository-consistent equivalent name chosen during
12D's own design step) reports whether the application's already-required
local dependency layer is usable — distinct from, and never confused
with, business-state validation, `HumanReview` validation, assessment
correctness, database-content validation, model-approval state, training
readiness, or operational/mission readiness of any kind. In the in-memory
repository-backend configuration, the application has no external
dependency and is always ready. In the PostgreSQL-backed configuration
(`REPOSITORY_BACKEND=postgres`), readiness reflects D11 below.

### D11 — Postgres readiness uses a pure connectivity probe

The PostgreSQL readiness check is a minimal, pure connectivity probe (e.g.
a trivial `SELECT 1`-shaped check or an equivalent connection-pool check)
— never anything that reads, counts, or otherwise inspects any domain
table's content or row shape.

### D12 — Readiness never reads governed domain tables or exposes connection details

The readiness probe must never query `human_reviews`, `audit_events`, or
any other governed domain table; never mutate data; never run a database
migration; and, on failure, must never expose a DSN, host, username,
password, raw SQL text, a raw driver exception, or a stack trace. A
readiness failure returns a bounded, generic response only, mirroring the
existing sanitized-error-envelope discipline in `docs/api-v1.md`.

### D13 — The OpenAPI path-set change for `/ready` is deliberate and test-governed

`backend/tests/api/test_http_health_and_openapi.py`'s pinned exact-path-set
assertion (currently 30 paths) must be updated deliberately, not
accidentally, if and only if `/ready` is ultimately implemented as a
normal `/api/v1`-adjacent OpenAPI-documented route. Task 12D explicitly
owns this update; it must never be discovered as an incidental test
failure.

### D14 — No metrics platform, tracing, log shipping, or external telemetry

Phase 12 introduces no metrics platform (Prometheus/Grafana or
equivalent), no distributed tracing (OpenTelemetry spans or equivalent),
no log aggregation or shipping mechanism, and no SaaS telemetry
integration (Datadog, Splunk, an Elastic/ELK stack, or equivalent). No
external dependency or secret is introduced merely for observability.

### D15 — No authentication, deployment, MCP, or live-data expansion

Phase 12 introduces no authentication or authorization mechanism, no
change to deployment posture (no reverse proxy, no non-loopback binding,
no cloud/Kubernetes hosting, no public ingress, no remote client, no
multi-tenant hosting), no MCP exposure of any kind, and no live/operational
data source (no live threat feed, streaming ingestion, external connector,
or real-world/classified/CUI/targeting data). The roadmap's existing
"Later phases | MCP exposure | Not yet defined" placeholder is unchanged
and unassigned to any phase number by this ADR; MCP introduces a new
caller/trust surface and requires its own separately-approved architecture
decision before any implementation, and `HumanReview` mutation must never
become MCP-callable under Phase 12.

### D16 — `HumanReview` authority is unchanged

Nothing in Phase 12 touches `HumanReview`/`app.review.workflow`,
`reviewer_id` presentation, `GET /assessments/{id}/reviews`'s status as the
sole live `HumanReview`-disposition authority, or any other existing
human-authority boundary (ADR-0016/0017/0018).

### D17 — Frontend CI is explicitly out of Phase 12

This planning session's earlier read-only review separately identified a
genuine, unrelated gap: no frontend CI workflow exists
(`.github/workflows/` contains only `backend-ci.yml`) despite `frontend/`
having its own `npm run lint`/`npm run typecheck`/`npm run test:run`
scripts. This is explicitly recorded as its own future engineering-
hardening candidate, not folded into Phase 12 — Phase 12 stays bounded to
runtime observability/readiness behavior rather than becoming a general
engineering-infrastructure cleanup phase. No CI file is added or modified
by Task 12A.

### D18 — No migration expected

Phase 12 adds no persisted domain table, no repository, and no
`UnitOfWork`; no Alembic migration is expected for any of Tasks 12B–12E as
currently scoped.

### D19 — Dependency additions require separate justification

Python's standard-library `logging` module is preferred unless concrete
repository evidence, found during 12B's own implementation, proves it
cannot meet D2–D6's locked requirements. A new structured-logging
dependency is **not expected** and **must be justified separately** (a
bounded approval step during 12B) rather than pre-authorized here merely
for convenience; `structlog` or any other third-party logging library is
not pre-approved by this ADR.

**Implementation evidence (2026-09-13):** Task 12B confirmed D19's
expectation was met — Python's standard-library `logging` module was
sufficient to satisfy D2–D6's requirements. No new structured-logging
dependency (`structlog` or otherwise) was introduced anywhere in Phase 12.
This is a record of implementation evidence, not a new architectural
decision.

### D20 — Phase closeout and regression expectations

Phase 12 is considered ready for formal closure only once: structured
logging is active across FastAPI and designated CLI paths with no
credential/raw-provider-response leakage; `AuditEvent` remains
authoritative and mechanically separate from operational logs; a
correlation id is emitted for every HTTP request with any inbound value
safely validated and never entering a pure domain model; no response-body
schema drift occurred; CORS is unchanged; `/health` remains liveness-only;
`/ready` has the bounded readiness semantics D10–D13 define; the OpenAPI
contract is intentionally updated for `/ready`; backend tests, security
regressions, and architecture-boundary tests are all green; no migration,
external credential, or MCP/authentication/deployment/live-data expansion
occurred; documentation is current and cross-consistent; zero blocking
reviewer findings remain; and Phase 12 is merged and post-merge verified
before it is marked closed — mirroring every phase from 6 onward.

### Task ownership: 12A–12E

**12A — Roadmap reconciliation, scope lock, and architecture decision.**
Owned files: this ADR; `docs/roadmap.md`; `docs/architecture.md`;
`README.md`. Allowed dependencies: none (prose only). Prohibited: any code,
test, dependency, configuration, migration, or CI change; documenting
`/ready` in `docs/api-v1.md` as an existing route (no runtime capability
exists yet). Tests: none (docs-only); a cross-consistency pass by
`architecture-reviewer`. Reviewers: `architecture-reviewer`,
`security-governance-reviewer`, `test-auditor`. Checkpoint: one commit,
docs only. Definition of done: Phase 12 formally defined, in-scope
capabilities and non-goals locked, the ADR-requirement question resolved
as REQUIRED, and every edited document cross-consistent.

**12B — Structured logging.** Owned files: a new observability module
under `backend/app/`; wiring in `backend/app/api/app.py` and
`backend/scripts/_shared.py`.

**Implementation note (2026-09-13):** Task 12B's actual implementation
also touched `backend/app/config.py`, adding one minimal `get_log_level()`
helper beyond this ADR's original owned-files wording above. This was an
approved, bounded implementation extension: its sole purpose is reading
the optional `LOG_LEVEL` environment variable for the new logging
module's level configuration, mirroring `get_repository_backend()`'s
existing validate-and-default convention already in that file. It
introduces no settings-framework migration, no new dependency, and no
trust-boundary change — `config.py` remains exactly what it already was,
a narrow environment-variable reader.

Allowed dependencies: Python's standard
`logging` module (D19). Prohibited: any external sink/credential (D3);
any domain-model change; treating a log line as satisfying
`audit.record_event()` (D2); any import from `app.review`, `app.audit`,
`app.scoring`, `app.orchestration`, `app.repositories`, or `app.services`
(the new module is a pure, standalone cross-cutting concern with no
domain/persistence dependency of its own). Tests: `backend/tests/unit/`
for log-record field shape; `backend/tests/security/` for a negative
credential/raw-provider-response-leakage test, alongside
`test_real_data_indicators.py`/`test_theming_boundaries.py`; a dedicated
architecture-boundary test statically proving the new module carries none
of the prohibited imports above, mirroring the existing
`test_architecture_boundary.py` precedent already established for
`app/retrieval_evaluation/`, `app/explanation/`, `app/claims/`, and
`app/retrieval/`. Reviewers: `test-auditor`, `security-governance-reviewer`,
`architecture-reviewer`. Dependencies: 12A. Checkpoint: structured logs
consistent across HTTP and CLI paths; full backend regression green.
Definition of done: no credential or raw provider response is ever
logged, proven by test; the new module's architecture-boundary test
passes.

**12C — Request correlation IDs.** Owned files: new middleware in
`backend/app/api/app.py`; tests in `backend/tests/api/`.

**Implementation note (2026-09-13):** Task 12C's actual implementation
also added `backend/app/observability/context.py`, plus focused unit and
security test coverage, beyond this ADR's original literal owned-files
wording above. `context.py` was required to define the correlation-id
`ContextVar` in a module importable by both the middleware
(`app/api/app.py`) and the logging formatter (`app/observability/logging.py`)
without a circular import between them — mirroring the same
already-approved planning-time scope clarification precedent Task 12B set
for `app/config.py` immediately above. Its setter/reset mechanics
(`_set_correlation_id`/`_reset_correlation_id`) remain internal, called
only by the `app/api/app.py` middleware; correlation context remains
operational metadata only (D4), and no identity/domain/`AuditEvent`
boundary changed.

Allowed
dependencies: FastAPI/Starlette middleware primitives already in use.
Prohibited: any response-body schema change (D7); any CORS widening (D8);
any domain-model field (D5); trusting an unsanitized inbound header (D6).
Tests: header-present-on-every-response; a spoofed/malformed-header
sanitization negative test; a CORS-non-widening regression. Reviewers:
`security-governance-reviewer`, `test-auditor`. Dependencies: 12A (12B
recommended first, not required). Checkpoint: header present on every
response; `test_http_health_and_openapi.py` unaffected in shape.
Definition of done: the canonical header name is chosen and recorded; the
sanitization negative test passes.

**12D — Readiness endpoint.** Owned files: `backend/app/api/app.py` or a
new route module; `docs/api-v1.md`. Allowed dependencies: the existing
repository-backend selection already in `app.config`/`app.api.app`.
Prohibited: querying any governed domain table (D12); leaking connection
detail on failure (D12); silently changing the pinned OpenAPI path count
(D13). Tests: `backend/tests/api/` for the route contract;
`backend/tests/db/` for a deterministic, non-sleep-based Postgres-
unreachable failure-path test with a no-internal-detail-leak assertion; a
CORS-non-widening regression. Reviewers: `security-governance-reviewer`,
`test-auditor`. Dependencies: 12A. Checkpoint: `/ready` reports readiness
correctly for both backend configurations; the pinned OpenAPI test is
deliberately updated. Definition of done: readiness semantics match D10–
D13 exactly, proven by test.

**12E — Phase 12 integration, documentation, and closeout.** Owned files:
`README.md`, `docs/roadmap.md`, `docs/architecture.md`, `docs/api-v1.md`.
Allowed dependencies: none (prose plus cumulative regression only).
Prohibited: any new capability. Tests: none new; full regression re-run
only. Reviewers: `architecture-reviewer`, `security-governance-reviewer`,
`test-auditor`. Dependencies: 12B–12D. Checkpoint: cross-document
consistency; zero blocking reviewer findings. Definition of done: matches
this repository's own closeout convention (mirrors Phase 7A/9D/10F/11's own
docs-closeout tasks).

### Explicitly out of scope for all of Phase 12

MCP exposure of any kind (D15); a metrics platform, distributed tracing,
or external log aggregation/shipping (D14); any new external credential;
authentication/authorization or RBAC of any kind; public/production
deployment, a reverse proxy, non-loopback binding, cloud/Kubernetes
hosting, or multi-tenant hosting; live/operational threat feeds, streaming
ingestion, external connectors, or real-world/classified/CUI/targeting
data; a frontend CI workflow (D17, its own future candidate); a database
migration; and any change to `HumanReview` authority, CORS policy, or API
versioning — each requiring its own future ADR if ever pursued.

## Consequences

- `docs/roadmap.md` gains a Phase 12 row and section (this ADR's companion
  edit, performed by Task 12A itself, not by this ADR alone).
- `docs/architecture.md` and `README.md` gain a concise Phase 12
  status/boundary summary, mirroring every prior phase's identical
  pattern.
- Every future Phase 12 task (12B–12E) requires its own
  approved plan before it begins, exactly as required for every phase from 5A onward.
- The permanent constraints in D2 (audit/log separation) and D5
  (correlation-id domain boundary) apply beyond Phase 12 itself — any
  future phase that adds logging or request-scoped metadata must respect
  them without requiring a fresh ADR to restate them.
- This ADR does not itself authorize any task for
  12B–12E; each requires its own future approved plan.
