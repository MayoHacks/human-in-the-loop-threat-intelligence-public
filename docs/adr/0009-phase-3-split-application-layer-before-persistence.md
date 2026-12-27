# 0009. Split Phase 3 into an application/API layer (3A) before persistence (3B)

## Status

Accepted. Clarified 2026-07-20 during Phase 3A implementation — see
"Clarification (2026-07-20): ingestion boundary" at the end of this record.
The original text above and below is preserved unedited.

## Context

Phase 2 delivered a complete in-process vertical slice: deterministic
scoring, human review, and an append-only audit trail, all as pure functions
over caller-supplied state (ADR-0007). The next milestone adds two things
that had previously been treated as one undifferentiated "Phase 3": an
application/API boundary, and a real database.

Two problems forced this decision before any Phase 3 code was written.

**1. "Phase 3" was documented as the persistence phase, in exactly two
places, and nowhere else.** `docs/architecture.md` and ADR-0007 each contain
a forward reference calling Phase 3 "persistence" work. No document defined
Phase 3 positively; there was no roadmap file at all. Phase identity lived in
scattered prose, which had already caused one documented drift — the
2026-07-19 correction in `docs/open-questions.md`, where stale "Phase 2
(Postgres/ingestion)" references had to be reworded retroactively.

**2. Bundling the API and the database into one phase inverts the useful
dependency order.** The repository *layer* and the *persistence backend* are
separable: a repository protocol is an interface, and an interface does not
require a database to exist. Bundling them would mean designing repository
contracts against a live Postgres schema rather than against the domain.

This project already has a precedent for the opposite ordering. ADR-0003
establishes interfaces-before-providers, and `RiskModel`
(`backend/app/scoring/interfaces.py`) was defined and tested against a
deterministic implementation long before any real provider existed.

## Decision

Split Phase 3 into two sequential sub-phases, and create
`docs/roadmap.md` as the canonical phase-to-scope mapping.

**Phase 3A — application and API layer.** Application services, repository
protocols, in-memory repository adapters, a FastAPI interface, typed
transport schemas, dependency injection, and application and API tests. No
database, ORM, migration tool, container runtime, or authentication.

**Phase 3B — persistence.** PostgreSQL, SQLAlchemy, Alembic, Docker Compose,
persistent repository adapters, transaction boundaries, and database
integration tests. Phase 3B implements the *same* repository protocols
defined in 3A, so the application and API layers do not change when the
database arrives. Phase 3B also owns the database-level audit-immutability
enforcement left open by ADR-0004.

A sub-split was chosen over renumbering (API = Phase 3, persistence = Phase
4) so that ADR-0002's informal forward anchors ("at least Phase 5", "Phase 8
MCP integration") are not shifted by one, and so the existing
`phase-3-api-application-layer` branch name stays accurate.

**Governance split.** `docs/roadmap.md` governs phase-to-scope mapping. The
latest applicable ADR governs architectural rationale. Earlier ADRs are
preserved as historical records rather than rewritten.

### Effect on earlier phase-number assumptions

| Reference | Treatment |
|---|---|
| ADR-0007, Consequences ("Phase 3's persistence work can wrap these pure functions in a repository layer") | **Clarified, not superseded.** The architectural claim remains true. Under this split the repository layer is 3A and the persistence backend is 3B; only the phase label was imprecise. ADR-0007's Status remains Accepted and its Decision is unchanged. |
| ADR-0002, Consequences ("Sprint 0 through at least Phase 5 require no container orchestration") | **Partially superseded.** The specific phase bound is superseded: Docker Compose arrives in Phase 3B. The underlying decision — a modular monolith composed in-process, with no network boundary between backend modules — is unchanged and remains in force. A single local Postgres container is a development-environment dependency, not container orchestration or service discovery between modules. |
| ADR-0004 ("a later persistence phase" for DB-level audit immutability) | **Unaffected.** Deliberately written phase-number-agnostic after the 2026-07-19 drift. That phase is now specifically Phase 3B. |
| ADR-0003 (interfaces before providers) | **Unaffected, and reinforced.** Phase 3A applies the same pattern to repository protocols that ADR-0003 established for `RiskModel`. |
| `docs/architecture.md` ("Phase 3's persistence layer") | **Clarified.** Now refers to Phase 3B. |

### Authentication

Authentication and authorization are **deferred beyond Phase 3A**, remaining
scoped to the dashboard phase as stated in `docs/safety-and-scope.md`. Phase
3A adds no authentication mechanism and no authenticated identity binding.

This is a deliberate, recorded acceptance of the following residual risks:

- `HumanReview.reviewer_id` (`backend/app/schemas/review.py`) is a
  client-suppliable string with no binding to a verified identity. Through
  Phase 2 this is inert, because the only caller is the test harness. From
  Phase 3A onward, a reviewer identity recorded in the audit trail is
  self-asserted by the caller and is not evidence that a specific human made
  the decision.
- No authenticated identity backs any `HumanReview` created through the API.

Deferral is considered acceptable **only because Phase 3A's exposure is
bounded**: the Phase 3A API is a local-development interface. It is not to be
bound to a public interface, reverse-proxied, tunnelled, or deployed. That
boundary is what makes the deferral defensible, so it is recorded here rather
than left implicit.

Revisit trigger: the dashboard phase, or any change that makes the API
reachable beyond the developer's machine — whichever comes first.

### Test layout

Application and API tests are kept separate from the existing domain tests.
Phase 1 and Phase 2 tests are not reorganized.

- `backend/tests/{unit,integration,security}/` — unchanged. `integration/`
  retains its existing meaning: in-process composition tests across domain
  modules, with no I/O.
- `backend/tests/api/` — new in Phase 3A, for FastAPI endpoint and
  application-service tests.
- `backend/tests/contract/` — new in Phase 3A, for the repository-contract
  suite. Phase 3A registers the in-memory adapter; Phase 3B adds a
  PostgreSQL adapter to the same suite rather than writing separate tests.

This avoids `integration/` coming to mean two incompatible things (fast
in-process tests versus tests requiring a running database).

## Consequences

- Repository contracts are designed against the domain and validated against
  in-memory adapters before any database exists; Phase 3B supplies a new
  implementation of an already-tested interface.
- Some correctness properties cannot be observed until Phase 3B, and are
  accepted as known Phase 3A limitations: duplicate-key rejection,
  storage-level append-only enforcement, result ordering, transaction
  atomicity, and timezone round-trip fidelity. Phase 3A's repository
  contracts should state these expectations explicitly even where the
  in-memory adapter cannot fail them.
- Phase 3A's audit trail is process-lifetime only and is not tamper-evident
  at the storage layer. ADR-0004's database-level enforcement remains a
  prerequisite of Phase 3B and must not be read as satisfied by 3A.
- Repository protocols must speak only in frozen domain objects and raise
  `app.errors.DomainError` subclasses, never leaking adapter-specific types
  (a SQLAlchemy `Session`, a dict handle) into their signatures. Otherwise
  the 3A/3B boundary dissolves and the shared contract suite cannot run
  against both adapters.
- Repository protocols must be placed so the existing acyclic import
  direction (`schemas → {scoring, review, audit} → orchestration`) is
  preserved — in particular, not inside `app.schemas`.
- Adding an HTTP layer introduces a new source of nondeterminism that
  ADR-0007's "no wall-clock reads" rule did not have to consider. Phase 3A
  must keep `generated_at`/`occurred_at` caller- or clock-injected rather
  than read from the wall clock inside a request handler, and must not thread
  per-request identifiers into fields asserted by the existing determinism
  tests.
- The existing 168-test suite, and the determinism tests in particular, must
  continue to pass unmodified across both sub-phases.

## Clarification (2026-07-20): ingestion boundary

Nothing above is retracted; this section resolves an ambiguity found while
implementing Phase 3A. The Decision's synthetic-data constraint was written
as "restricted to referencing pre-existing synthetic IDs rather than
accepting free-form narrative/content text from the caller." Read literally,
that forbids any endpoint from accepting event content at all — which would
leave a Phase 3A API with an empty runtime, no seed endpoint, and therefore
no way for data to enter the system.

The constraint is hereby scoped as follows.

**It applies to downstream derived resources** — assessments, reviews, and
audit-linked workflow records. These must reference pre-existing synthetic
identifiers and must never accept an inline source-event payload.
Accordingly `POST /api/v1/assessments` takes a `source_event_id` and
approved parameters only.

**It does not apply to the bounded synthetic-event ingestion boundary.**
`POST /api/v1/events` (with `/evidence` and `/entities`) exists precisely to
create the canonical source record and assign or validate its identifier, so
it must accept caller-supplied content. It does not create an assessment,
and no combined ingest-and-assess endpoint exists in Phase 3A.

Ingestion is gated on provenance instead: `origin_type ==
SYNTHETIC_GENERATOR` with populated `generation_metadata`, enforced in
`app.services.ingestion`. This is the strongest structurally available
check, because `is_synthetic` is typed `Literal[True]` on every domain model
and can therefore never be false — validating it would be a no-op.

**This is an attestation gate, not verification.** It establishes that a
payload claims a named generator run; it does not establish that the content
is genuinely synthetic. It is weaker than the original wording implies and
is recorded as such rather than presented as proof of synthetic origin.
`reject_real_data_indicators` remains a heuristic PII/format guard only.

The broader ingestion pipeline — external feeds, ETL, streaming, file
upload, connectors — remains out of scope.
