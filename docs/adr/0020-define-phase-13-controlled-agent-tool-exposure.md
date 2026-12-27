# 0020. Define Phase 13: Controlled Agent Tool Exposure (MCP Adapter, Read-Only Capability Surface)

## Status

Accepted. This ADR was reviewed for architecture, security, and test coverage across two
planning rounds — a phase-definition round evaluating Phase 13's overall
direction against competing candidates, and this Task 13A round resolving
the two previously-open hard architecture questions (the readiness
service boundary and the MCP server's session-factory lifecycle) and
locking the exact tool allowlist against verified, real service
signatures. All three reviewers returned PASS in both rounds. This ADR
locks Phase 13's scope, non-goals, and architecture constraints. Task 13A
(this ADR, plus the companion
`docs/roadmap.md`/`docs/architecture.md`/`docs/safety-and-scope.md`/
`README.md` updates) is complete. Tasks 13B (MCP scaffold and first two
tools), 13C (remaining four read-only tools), and 13D (13D.1
architecture/security hardening, the 13D.2-P0 startup-sanitization
prerequisite, and 13D.2 runtime/integration hardening) are each
implemented under their own approved plan and each
independently reviewed; Task 13D is closed. Task 13E (this closeout:
documentation and integration reconciliation across this
ADR/`docs/roadmap.md`/`docs/architecture.md`/`README.md`) is likewise
complete. See "Implementation record (Task 13E, 2026-09-23)" at the end
of this ADR for the per-task commit history, merge record, validation
note, and residual limitations.

**Phase 13 is merged to `main` via PR #22, post-merge verified, and
closed.** All five tasks (13A–13E) are implemented, independently
reviewed, and committed; the feature branch's pre-merge audit, the pull
request, the merge, and post-merge verification are all complete —
mirroring every phase from 6 onward. No subsequent phase is defined by
this ADR.

## Context

Phases 1–12 are implemented, merged, and closed on `main`. The system
already implements a complete, deterministic, human-authoritative loop:
synthetic ingestion, deterministic risk scoring, BM25 retrieval,
deterministic explanation, an optional LLM-backed analyst narrative
gated by a nineteen-check deterministic verifier, `HumanReviewPacket`
composition, `HumanReview` (the sole authoritative human-decision
mechanism), and an append-only `AuditEvent` trail — all behind a
31-path OpenAPI-pinned `/api/v1` contract with 22 registered public
errors. Phase 10 added a predominantly read-only operator dashboard with
one narrowly gated `HumanReview` mutation workflow. Phase 11 hardened the
API contract. Phase 12 added structured operational logging, HTTP
request correlation, and a `GET /ready` dependency-readiness endpoint.

A dedicated read-only planning session, followed by this Task 13A round,
surveyed the system's remaining capability gaps against the capstone's
own stated end-state: a human-in-the-loop agentic AI framework that
processes synthetic data, produces ranked evidence-grounded assessments,
preserves human authority, remains auditable, and **"can expose useful
system capability to an operator or controlled agent."** That last
clause names the one architectural capability this repository has not
yet built. The roadmap's own "Later phases | MCP exposure | Not yet
defined" placeholder has persisted, unassigned, across six consecutive
phase ADRs (Phase 7 through Phase 12), each of which evaluated it and
deliberately deferred it rather than rejecting it. ADR-0014 (Phase 6)
went further and explicitly named "tool-using agent capability" as an
item requiring its own future ADR before any implementation — this ADR
is that future ADR.

Five other candidate directions were evaluated and rejected in favor of
this one: a bespoke non-MCP tool protocol (strictly dominated — MCP is
the standard this repository's own optional Anthropic integration
already anticipates, and inventing a proprietary protocol forfeits that
ecosystem for no benefit); integration/packaging/release hardening
(already explicitly judged lower architectural value in ADR-0019's own
Context section, and nothing has changed since to revisit that
judgment); a second LLM critic/multi-agent orchestration (ADR-0014 D1
explicitly deferred this pending evaluation data, which Phase 7
supplied, but it adds nondeterministic complexity without closing any
open capstone gap); further evaluation/benchmark expansion (Phase 4A/7
already cover this substantially, diminishing returns); and frontend CI
(a genuine, real, already-disclosed gap — ADR-0019 D17 — but every ADR
that named it called it "engineering-hardening," never a phase-worthy
architectural capability).

**On the readiness boundary and session-lifecycle questions.** The
phase-definition round found one genuine implementation-blocking
question and one open design question, both resolved by direct code
inspection during this Task 13A round: `backend/app/api/v1/routes/
readiness.py`'s Postgres connectivity probe is currently a private,
route-module-local function with no `app/services/*` equivalent (D4
resolves this by extraction); and the MCP server's session-factory
lifecycle needed to be explicitly distinguished from both
`app.api.app.create_app()`'s pattern and `backend/scripts/_shared.py`'s
CLI pattern, since neither is a literal fit for a long-lived,
many-tool-calls server process (D12 resolves this).

## Decision

Define **Phase 13 — Controlled Agent Tool Exposure (MCP Adapter,
Read-Only Capability Surface)** as the next roadmap phase after 12.
Phase 13 introduces a thin, local, stdio-only Model Context Protocol
(MCP) adapter exposing exactly six read-only tools over the existing
application-service boundary — while changing none of this project's
existing trust boundary, domain authority, deployment posture, mutation
surface, or HTTP contract. MCP is an external protocol adapter, never
the domain architecture: every tool is a thin translation layer over an
already-existing, already-tested application service; no business logic
is duplicated or reimplemented inside `app/mcp/`.

```
existing app/services/* application services (unchanged)
        |
        v
thin app/mcp/ protocol adapter (new; schemas, tool dispatch, MCP wiring)
        |
        v
local stdio MCP transport (subprocess, no network listener)
```

### D1 — Transport: stdio only

Phase 13's MCP server communicates exclusively over stdio (standard
input/output of a local subprocess). No HTTP MCP transport, no
Server-Sent-Events transport, no remote MCP, no TCP/Unix-socket
listener, and no public listener of any kind is introduced or
authorized by this ADR. A future phase that wants network-reachable MCP
requires its own separate ADR and its own fresh auth-boundary analysis.

**Auth revisit: NOT TRIGGERED.** ADR-0009's original trigger, restated
by ADR-0018 D20, fires on: the API/dashboard being exposed beyond the
developer's own machine, browser mutation scope widening, `reviewer_id`/
any actor field being presented as an authenticated identity, or
user/role-specific authorization being introduced. A stdio subprocess
opens no socket and therefore cannot make anything reachable beyond the
developer's own machine; Phase 13 adds zero mutation surface (D2); no
tool accepts or forwards a `reviewer_id`/actor parameter (D6); and no
role model is introduced. None of the four trigger conditions fire.
Independently confirmed against the exact final six-tool design by
`security-governance-reviewer` in both planning rounds.

### D2 — Read-only first: no mutation tools in this phase

Phase 13 exposes read-only capability only. No MCP tool may create,
modify, approve, reject, or escalate any domain state. No ingestion
mutation, no training/model-lifecycle mutation, no `HumanReview`
mutation, and no other domain-state mutation is reachable through any
tool defined by this ADR. Any future MCP mutation capability requires
its own separate future ADR, its own fresh auth/trust-boundary
reconsideration, and its own explicit `HumanReview`-authority analysis —
none of that is pre-authorized here.

### D3 — Service boundary: MCP is a third caller of `app/services/*`, never a fourth persistence path

The MCP adapter reuses the exact same application-service functions the
existing HTTP routes (`app/api/v1/routes/*.py`) and CLI scripts
(`backend/scripts/*.py`) already call — it is a third thin caller of an
already-proven boundary, not a new one. Verified against actual
repository code (this Task 13A round):

| Tool | Service reused |
|---|---|
| `list_assessments` | `ListAssessments.execute() -> list[Assessment]` (`app/services/assessments.py`) |
| `get_assessment` | `GetAssessment.execute(assessment_id: UUID) -> Assessment` (`app/services/assessments.py`) |
| `get_review_packet` | `GetHumanReviewPacket.execute_for_assessment(assessment_id: UUID) -> tuple[...]` (`app/services/review_packet.py`) |
| `get_human_review_disposition` | `ListAssessmentReviews.execute(assessment_id: UUID) -> list[HumanReview]` (`app/services/reviews.py`) |
| `get_audit_history` | `GetAssessmentAuditHistory.execute(assessment_id: UUID) -> list[AuditEvent]` (`app/services/audit.py`) |
| `get_system_readiness` | the new shared `app.db.readiness.check_postgres_connectivity` (D4) |

`app/mcp/` must never import `app.repositories`, `app.adapters`, or
`app.db.engine` directly, and must never construct a SQLAlchemy session
or engine of its own outside the one explicit exception D4 defines. This
mirrors the acyclic dependency direction every prior phase has
maintained (`schemas -> {domain packages} -> services -> api`), with
`app/mcp/` taking the same position `app/api/` already occupies: a thin
transport-specific layer above `app/services/`, never a peer to it.

**Implementation note (2026-09-23, Task 13E reconciliation):** the
decision above is preserved unchanged; this note records how Tasks
13B/13C realized it. D12's lifecycle requires *something* inside
`app/mcp/` to build the process-lifetime runtime and open per-call units
of work — exactly the role `app.api.app.create_app()`/`app.api.v1.deps`
play for HTTP — so the blanket "must never import `app.repositories`,
`app.adapters`, or `app.db.engine`" wording above is realized as a
two-layer rule rather than a package-wide ban:

- **Composition root — `backend/app/mcp/server.py` only.** The single
  MCP composition root. It may import the engine builders
  (`app.db.engine.build_async_engine`/`build_session_factory`), the
  adapter unit-of-work/bundle construction (`app.adapters.memory*`,
  `app.adapters.postgres.*_unit_of_work`), narrow repository
  Protocol/type definitions (`app.repositories.interfaces`), and bounded
  repository error definitions (`app.repositories.errors`) — only as
  required for wiring, typing, and the bounded `record_not_found`
  mapping (D16). It constructs each approved application service and
  hands it to a tool handler; it contains no business logic of its own.
- **Tool handlers — `backend/app/mcp/tools.py`.** Reach data only
  through the approved application services (D3's table above) plus the
  D4 database-readiness helper (`app.db.readiness`). Never
  `app.adapters.*`, `app.db.engine`, `app.repositories.*`, or
  `app.mcp.server` (dependency direction is strictly
  `server.py -> tools.py`).

The composition-root exception does **not** allow MCP handlers to become
a repository or business-logic layer, and it does not widen which
services MCP may call. The permanent regression is
`backend/tests/unit/mcp/test_architecture_boundary.py`, which asserts
the composition-root imports are present in `server.py` and absent from
`tools.py`, and that no `app/mcp/` module imports the `HumanReview` write
path, `app.api`, or any generic-execution/network-transport capability.

### D4 — Readiness: extract, don't duplicate, don't self-call

`backend/app/api/v1/routes/readiness.py`'s current Postgres connectivity
probe is a private, route-module-local function
(`_check_postgres_connectivity`) with no `app/services/*` equivalent —
confirmed by direct inspection. Duplicating its logic inside `app/mcp/`
would create two implementations to keep in sync; having the MCP tool
call the HTTP `/ready` route would be an unjustified self-call across a
protocol boundary for no benefit; and reaching directly into
`app.repositories`/`app.adapters` would violate D3.

**Resolution:** extract the probe, unchanged in body, into a new,
small, shared infrastructure module — `backend/app/db/readiness.py`,
sibling to the existing `backend/app/db/engine.py` (which already owns
`build_async_engine`/`build_session_factory` and is explicitly
documented as a thin, connection-primitive module ignorant of its
caller) — as:

```python
async def check_postgres_connectivity(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await session.execute(text("SELECT 1"))
```

Both `GET /ready` and the new `get_system_readiness` MCP tool import and
call this one function. There is now exactly one implementation, not
two kept in parity — the extraction itself, not an ongoing test, is what
prevents drift. Each caller independently wraps the call in its own
bounded `except Exception` → sanitized-response logic; **the MCP
wrapper must implement its own exception sanitization and must not rely
on, or inherit from, the HTTP route's existing behavior** (confirmed
required by `security-governance-reviewer`). The extracted function's
behavior is unchanged from today: memory-mode readiness is decided by
the caller (no Postgres call at all), Postgres mode runs exactly one
static, parameterless `SELECT 1`, no domain table is ever queried, no
mutation, no retry, no second engine, and no `DATABASE_URL`
parsing happens inside the helper itself (the caller supplies an
already-built `session_factory`). `backend/tests/db/test_readiness.py`
requires zero changes: it exercises the probe exclusively through the
real HTTP route (`create_app(session_factory=...)`), never the private
helper directly, so its existing coverage is preserved by construction.

### D5 — Exact tool allowlist: six tools, closed

Phase 13 exposes exactly these six tools. A seventh tool requires its
own deliberate ADR/tool-allowlist amendment — never silent expansion —
enforced by a test that pins the exact tool-name set (mirroring
`test_http_health_and_openapi.py`'s exact-path-set precedent).

1. **`list_assessments`** — READ ONLY. Lists assessment summaries.
   Input: `limit: int = Field(default=50, ge=1, le=200)`. Reuses
   `ListAssessments.execute()`, which itself has no pagination
   parameter and returns every stored assessment; the MCP tool applies
   the bound by truncating that result after the call. **Documented
   tradeoff, not silently hidden:** the underlying database read is
   unbounded before truncation happens — this is accepted for the
   synthetic/capstone dataset this project's threat model already
   assumes, not represented as a bounded query. No `HumanReview`/
   `AuditEvent` involvement.
2. **`get_assessment`** — READ ONLY. Fetches one assessment by id.
   Input: `assessment_id: UUID`. Reuses `GetAssessment.execute()`. No
   `HumanReview`/`AuditEvent` involvement.
3. **`get_review_packet`** — READ ONLY. Fetches the composed evidence/
   claims/citations/analyst-narrative-if-eligible/deterministic-
   verification packet for an assessment — the same packet a human
   reviewer sees. Input: `assessment_id: UUID`. Reuses
   `GetHumanReviewPacket.execute_for_assessment()`. No `HumanReview`
   mutation; `AuditEvent` not involved (a read).
4. **`get_human_review_disposition`** — READ ONLY. Fetches the existing,
   authoritative `HumanReview` history for an assessment. Input:
   `assessment_id: UUID`. Reuses `ListAssessmentReviews.execute()`.
   Exposes visibility into `HumanReview` authority; can never create,
   modify, approve, reject, or escalate one (D6).
5. **`get_audit_history`** — READ ONLY. Fetches the append-only
   `AuditEvent` history for an assessment — the same fields the
   existing local `GET /assessments/{id}/audit-events` route already
   returns on this same machine; no broader disclosure. Input:
   `assessment_id: UUID`. Reuses `GetAssessmentAuditHistory.execute()`.
   Reading audit history never creates a new `AuditEvent` (D7).
6. **`get_system_readiness`** — READ ONLY. Bounded health/readiness
   signal mirroring `/ready`'s exact semantics. Input: none. Reuses the
   newly-extracted `app.db.readiness.check_postgres_connectivity` (D4).
   Never a business/domain/mission readiness concept.

### D6 — `HumanReview` authority is unchanged

`HumanReview`/`app.review.workflow` remains the sole authoritative live
human-decision mechanism, completely untouched by Phase 13. No MCP tool
may approve, reject, escalate, modify, or complete a review; set or
forward a `reviewer_id`; impersonate a reviewer; or change
`Assessment.review_status`/`Assessment.human_approved`.
`get_human_review_disposition` is visibility only — it can never itself
become, or imply, a decision. `CompleteAssessmentReview`
(`app/services/reviews.py`) must never be importable from `app/mcp/`,
enforced by a dedicated architecture-boundary test (D19).

### D7 — `AuditEvent` authority is unchanged

`AuditEvent`/`audit.record_event()` remains the sole authoritative
append-only record of governed domain actions. Read-only MCP tool calls
change no domain state and therefore never construct or append an
`AuditEvent` — they may produce an operational structured-log entry
only (D14), mirroring how an HTTP `GET` request today produces no
`AuditEvent` either. `get_audit_history` reading the audit trail is
itself still just a read. Any future MCP mutation tool, if one is ever
approved by its own separate ADR, must flow through the existing
governed mutation-plus-audit-append path — never a parallel audit
mechanism.

### D8 — Prohibited tool classes

Phase 13, and this ADR, explicitly prohibit ever exposing a tool
materially equivalent to: `execute_shell`, `execute_sql`, `run_python`,
`arbitrary_http_request`, `write_file`, `delete_file`,
`modify_database`, `approve_review_as_agent`,
`reject_review_as_agent`, `escalate_review_as_agent`,
`impersonate_reviewer`, `perform_attack`, `take_operational_action`,
arbitrary filesystem access, arbitrary URL retrieval, generic code
execution, `network_scan`, `port_scan`, `vulnerability_scan`, or any
`exploit_*`-class tool (named explicitly given this project's
threat-intelligence theming, where such a tool would be a plausible but
forbidden future addition — `docs/safety-and-scope.md`'s scenario-
theming boundaries already reject step-by-step attack/exploitation
guidance in generated content, and this extends the same prohibition to
tool capability). Also explicitly prohibited, not left implicit: any
free-text `search_*`/`query_*` tool that forwards unbounded caller text
into a query, filter, SQL, shell, filesystem, network, or
model-execution path. Phase 13 must never become a generic execution
gateway.

### D9 — Input schema policy

Every tool's input is a bounded Pydantic model: `extra="forbid"`, UUID
types for identifiers, bounded positive pagination
(`list_assessments`'s `limit` per D5), enums where applicable, no
arbitrary nested JSON blobs, no caller-supplied filesystem paths, no SQL
fragments, no shell strings, no arbitrary URLs, and no reviewer-identity/
actor parameter of any kind (D6).

### D10 — Output schema policy

Tool outputs are thin, MCP-specific response schemas mapped from the
already-existing application-service outputs — not a direct reuse of
HTTP DTO classes (avoiding coupling the MCP protocol layer to the HTTP
transport layer) and never a raw domain/ORM object. No MCP output may
expose broader fields than the equivalent existing read-only HTTP/
operator surface already exposes. Never included: raw exceptions,
credentials, DSNs, provider internals, stack traces, or a raw
`__dict__` serialization of anything.

### D11 — Dependency strategy: optional extra, never core

The official MCP Python SDK is added only as an optional
`pyproject.toml` extra (proposed name: `mcp`), never a core dependency —
mirroring the existing `anthropic` SDK precedent (Task 6F). The
repository must continue to boot, test, and demonstrate successfully
with no MCP dependency installed and no MCP server running. A
bounded-compatible version range (not an unbounded floor, not
necessarily an exact pin) is the expected policy, consistent with how
this repository treats its one other optional SDK extra; the precise
range is deferred to Task 13B, where current vendor-published version
evidence can be checked at implementation time — this ADR does not pick
a version number without that evidence. **No dependency manifest is
modified by this ADR or by Task 13A.**

**Implementation note (2026-09-23, Task 13E reconciliation):** Task 13B
selected the bounded range `mcp>=2.2,<3`, declared as the optional
`[project.optional-dependencies] mcp` extra and also listed in the `dev`
dependency group (mirroring how `anthropic` appears in both), so a
normal `uv sync` development environment includes it while the core
application does not require it. The MCP SDK import is confined to
`backend/app/mcp/server.py` and `backend/scripts/run_mcp_server.py`
(enforced by `backend/tests/unit/mcp/test_mcp_sdk_import_isolation.py`);
importing the `app.mcp` package root, the FastAPI app, or any CLI never
imports it. The entry point defers the SDK import so a missing install
surfaces as one fixed, bounded `stderr` message and a non-zero exit.
**Disclosed diagnostic limitation (not a capability limitation):** that
entry point's `except ModuleNotFoundError` is broad, so an unrelated
import-time `ModuleNotFoundError` would also be reported with the fixed
"MCP SDK missing" message. The message stays bounded and leaks nothing;
the limitation is diagnostic accuracy only and is recorded, not fixed,
by Phase 13.

### D12 — MCP server lifecycle: one long-lived process, one process-owned resource bundle

The MCP server is one long-lived local process — distinct from both
`app.api.app.create_app()`'s per-application-instance pattern and
`backend/scripts/_shared.py`'s per-CLI-invocation pattern, though it
borrows the *low-level* engine/session-factory construction primitives
(`app.db.engine.build_async_engine`/`build_session_factory`) both of
those already share. At server startup, if
`app.config.get_repository_backend() == "postgres"`, the server builds
one `AsyncEngine` and one session factory exactly once and stores them
for the process's lifetime; the memory backend needs no engine at all.
Every tool call that needs a database read opens its own short-lived
session from that one shared factory, exactly as one HTTP request does
today — sessions are never shared across concurrent tool calls. The
engine is disposed exactly once, at clean server shutdown. The MCP
server must never construct a new engine per tool call, never share
FastAPI's running event loop or process, and must never start FastAPI
merely to reach a service.

**Implementation note (2026-09-23, Task 13E reconciliation):** the
implemented lifecycle (`McpRuntime`/`build_runtime`/`run_server` in
`backend/app/mcp/server.py`) is:

- **Memory backend:** three process-lifetime in-memory repository
  bundles — the base `RepositoryBundle`, the `RetrievalRepositoryBundle`,
  and the `AnalystRepositoryBundle` — built once at startup and never
  rebuilt per call. No SQL engine and no SQL session factory exist in
  this mode.
- **Postgres backend:** one process-lifetime `AsyncEngine` and one
  process-lifetime session factory, built once at startup.
- **Per tool call:** short-lived session/unit-of-work contexts opened
  from that one factory and closed when the call ends. Sessions and
  units of work are never process-lifetime and never shared across
  concurrent calls. `get_review_packet` opens three sibling short-lived
  units of work (base, retrieval, analyst) for one invocation, all from
  the same process-lifetime factory — never a second engine or factory.
- **Shutdown:** in a `finally` on every exit path, the engine (Postgres
  mode only) is disposed exactly once, and only then is the
  `mcp.server.stopped` operational event emitted.

### D13 — Async model

The MCP server process owns its own asyncio event loop, entirely
separate from any FastAPI/uvicorn process. No `asyncio.run()` is nested
inside an already-running event loop. Concurrent tool calls must not
share a database session, a `tool_call_id`, or any other mutable
per-call state — each call's resources are scoped to that call alone,
composed from the one shared, process-lifetime session factory (D12).

### D14 — Observability: `tool_call_id`, distinct from `X-Request-ID`

Each tool call is assigned a fresh, server-generated `tool_call_id`
(UUID4) — reusing Phase 12's existing `app.observability` module
(`configure_logging`/`get_logger`/`log_event`) with `component="mcp"`.
`tool_call_id` is operational metadata only: non-identity, non-auth,
never a domain-model field, never an `AuditEvent` actor, and it is
**not** the HTTP `X-Request-ID` — that identifier is deliberately
request-scoped to an active HTTP request context (ADR-0019 D4/D6) and
reusing it here would blur a protocol boundary MCP calls simply don't
have. `tool_call_id` is not returned to the caller by default.

**Implementation note (2026-09-23, Task 13E reconciliation):** Task 13B
integrated `tool_call_id` into the existing Phase 12 structured-logging
module rather than adding a parallel mechanism: `log_event()` gained one
optional, explicitly typed `tool_call_id: UUID | None` parameter, and
`JsonFormatter` emits a `tool_call_id` key only when that parameter was
supplied (never `null`; every pre-existing call site is unaffected). It
is kept distinct from `correlation_id`, which remains sourced only from
the HTTP request-scoped context. One UUID4 is generated per tool call and
attached only to that call's `mcp.tool.completed` record; a structural
test pins the single production call site permitted to supply it. It
remains operational correlation only — not identity, not
authentication, not a `reviewer_id`, not an `AuditEvent` actor, not the
HTTP `X-Request-ID`, and not returned to the caller.

### D15 — Operational event vocabulary

Minimal, fixed events: `mcp.server.started`, `mcp.server.stopped`,
`mcp.tool.completed`. No tool arguments containing caller-controlled
free text are logged by default; no complete output DTO is logged; no
raw exception detail is logged. The vocabulary is not expanded beyond
these three without a documented reason.

### D16 — Error contract

MCP tool errors map from the same typed application/domain errors the
existing HTTP and CLI error-translation layers already handle, reusing
the same bounded, stable machine codes (e.g. `record_not_found`) rather
than inventing a large parallel MCP-specific error vocabulary. Every
mapped error carries a sanitized, bounded human-readable message and
never a raw exception string, stack trace, SQL fragment, DSN, or
credential — mirroring `backend/scripts/_shared.py`'s existing
CLI-boundary discipline. A dedicated `errors.py` is added only if Task
13B's actual volume of distinct mappings warrants a separate file.

**Implementation note (2026-09-23, Task 13E reconciliation):** the final
bounded tool-error set is four fixed codes, each with a fixed or
sanitized message: `validation_error` (input schema rejection),
`record_not_found` (the existing repository not-found error, reused),
`unknown_tool` (an unregistered tool name — the one MCP-specific code,
meaningful only at the MCP dispatch boundary), and `internal_error` (a
fixed generic message for any unexpected adapter defect; only
`Exception` is caught, never cancellation/`BaseException`). The volume
did not warrant a dedicated `errors.py`, and no new entry was added to
any shared/general error module or to the HTTP public-error registry
(still 22 registered, 22 documented). Task 13D.2-P0 separately fixed
**startup** configuration errors in `backend/scripts/run_mcp_server.py`:
an invalid `LOG_LEVEL`, an invalid `REPOSITORY_BACKEND`, or (Postgres
mode) a missing/invalid `DATABASE_URL` each produce one fixed, bounded
`configuration_error: ...` message on `stderr` and a non-zero exit — no
traceback, no reflection of the raw configuration value, and clean
`stdout` (the MCP protocol channel).

### D17 — Frontend and HTTP contract: zero change

Phase 13 changes zero frontend files and adds zero HTTP routes/OpenAPI
paths — MCP is a wholly separate, stdio-only protocol surface. The
Phase 12 HTTP contract must remain exactly as it is: 31 OpenAPI paths,
22 registered public errors, 22 documented public errors, and the
existing CORS policy unchanged. No dashboard MCP control, no browser MCP
client, and no MCP-specific frontend UI is introduced.

### D18 — Database and migration: zero change

Phase 13 introduces no schema change, no migration, and no new
persisted MCP-specific table. Every read-only tool reuses existing state
through the existing read services (D3); the one new production file
this ADR authorizes ahead of Task 13B's own plan, `app/db/readiness.py`
(D4), is a pure connectivity helper with no persistence surface of its
own.

### D19 — Required structural tests (owned by Task 13D, not 13A)

Phase 13 must include, before it can be considered closeable, dedicated
tests scoped to `app/mcp/`:

- a **new**, `app/mcp/`-scoped architecture-boundary test file (not an
  in-place extension of the existing `backend/tests/unit/
  test_human_authority_boundary.py`, which is hardcoded to exactly two
  scan roots — `app/analyst`/`app/analyst_evaluation` — and whose own
  directory-existence guard would need editing to add a third root; the
  new file may and should reuse that file's existing
  `find_forbidden_import_violations` detection logic rather than
  reimplementing it, and should re-disclose the same documented residual
  limitation — an `app/api/v1/deps.py`-style re-export evasion gap —
  in its own docstring);
- a service-boundary test proving `app/mcp/` imports only the six named
  `app/services/*` functions (D3) plus `app.db.readiness` (D4), never
  `app.repositories`/`app.adapters`/`app.db.engine` directly;
- a read-only structural-test proving no tool dispatch path can reach
  `CompleteAssessmentReview` or any other mutation service (D6);
- an exact tool-allowlist pin (D5) that fails on any silent seventh
  tool;
- adversarial-input tests (oversized identifiers, malformed UUIDs,
  negative/excessive pagination, unknown fields, path-traversal-shaped
  strings, SQL-shaped strings, shell-shaped strings, prompt-injection-
  shaped text, unknown tool name, duplicate/ambiguous arguments) — all
  must be rejected or bounded, never executed or reinterpreted as
  instructions;
- bounded error-mapping tests (D16) proving no credential/DSN/stack
  trace ever reaches a tool-error response;
- an in-process concurrency-isolation test (constructing the MCP
  server/dispatch object directly, racing two tool calls via
  `asyncio.gather`/a test-only barrier — not a literal two-process
  stdio-pipe race, since MCP stdio is one pipe per client and cannot
  cleanly host that);
- one or two true end-to-end stdio subprocess tests (server starts,
  `initialize` succeeds, tool listing matches the exact D5 allowlist,
  one representative tool executes, clean shutdown, no network port
  opens — no sleep-based synchronization);
- a network-zero test (no HTTP/socket-listener API importable from
  `app/mcp/`);
- a readiness-tool test reusing `backend/tests/db/test_readiness.py`'s
  existing fake-session-factory fixtures against the new
  `app.db.readiness` location (D4);
- a `list_assessments` bound-regression test (e.g.
  `test_list_assessments_tool_truncates_to_le_200`) proving the `le=200`
  constraint cannot silently regress.

**Implementation note (2026-09-23, Task 13E reconciliation):** every
test above exists. The service-boundary bullet is realized per the D3
implementation note: the "never `app.repositories`/`app.adapters`/
`app.db.engine`" assertion applies to the tool-handler layer
(`tools.py`), while the composition-root imports are asserted *present*
in `server.py`. MCP testing is not confined to one directory; it follows
this repository's existing test-layout categories:

- `backend/tests/unit/mcp/` — unit-level MCP tests (per-tool handlers,
  the exact tool-allowlist pin, SDK import isolation, the
  `app/mcp/`-scoped architecture boundary, `tool_call_id` call-site and
  event tests, and the Task 13C stdio subprocess smoke test).
- `backend/tests/mcp/` — runtime/integration hardening (Task 13D.2):
  in-process concurrency isolation, lifecycle, optional-dependency
  isolation, runtime error sanitization, and the six-tool memory-mode
  stdio subprocess E2E.
- `backend/tests/security/` — MCP architecture/security regressions
  (`test_mcp_tool_safety.py`, `test_mcp_read_only_authority.py`,
  `test_mcp_adversarial_inputs.py`).
- `backend/tests/db/` — real-PostgreSQL MCP regressions
  (`test_mcp_get_review_packet.py`, `test_mcp_stdio_postgres_e2e.py`)
  and the shared readiness-probe coverage in `test_readiness.py`;
  Docker-backed, like every other `db/` test.
- `backend/tests/scripts/` — entry-point and startup-sanitization
  coverage (`test_run_mcp_server_entry_point.py`,
  `test_run_mcp_server_startup_sanitization.py`).

### D20 — Explicitly out of scope for all of Phase 13

Remote MCP; HTTP/SSE MCP transport; any mutation tool; `HumanReview`
mutation; authentication/RBAC of any kind; any new reviewer-identity
semantics; generic code execution; free-text query surfaces; network/
port/vulnerability scanning or exploit-execution tools; filesystem
mutation; arbitrary web retrieval; a dashboard/frontend MCP UI; live or
real-world operational data; classified/CUI data; real military
operational feeds; targeting; offensive cyber action; any new database
schema or migration — each requiring its own future ADR if ever
pursued. This ADR does not define Phase 14.

### Task ownership: 13A–13E

**13A — Architecture/ADR lock.** Owned files: this ADR;
`docs/roadmap.md`; `docs/architecture.md`; `docs/safety-and-scope.md`;
`README.md`. Allowed dependencies: none (prose only). Prohibited: any
code, test, dependency, configuration, or migration change; creating
`app/mcp/`; installing the MCP SDK. Tests: none (docs-only). Reviewers:
`architecture-reviewer`, `security-governance-reviewer`, `test-auditor`.
Checkpoint: one commit, docs only. Definition of done: Phase 13 formally
defined, the readiness and session-lifecycle questions resolved, the
exact six-tool allowlist locked, and every edited document
cross-consistent.

**13B — MCP scaffold.** Owned files: `backend/app/db/readiness.py`
(the D4 extraction); `backend/app/mcp/{__init__,server,schemas}.py`;
`backend/scripts/run_mcp_server.py`; `pyproject.toml` (the new optional
`mcp` extra, D11). Delivers: server lifecycle (D12/D13), the
`get_system_readiness` and `get_assessment` tools. Dependencies: 13A.

**13C — Remaining read-only tools.** Owned files:
`backend/app/mcp/tools.py` (or a capability-split equivalent Task 13B's
own scaffold suggests). Delivers: `list_assessments` (with its D5
bound), `get_review_packet`, `get_human_review_disposition`,
`get_audit_history`. Dependencies: 13B.

**13D — Adversarial/security/integration hardening.** Owned files:
`backend/tests/unit/mcp/test_architecture_boundary.py`;
`backend/tests/mcp/` (new test category); `backend/tests/security/
test_mcp_tool_safety.py`. Delivers every test D19 requires. Dependencies:
13B, 13C.

**13E — Documentation/integration closeout.** Owned files:
`docs/roadmap.md`; `docs/architecture.md`; `README.md`; this ADR.
Cumulative regression, including the full Phase 12 contract (D17).
Dependencies: 13B–13D.

**Implementation note (2026-09-23):** Tasks 13B–13D realized the
owned-files wording above with bounded, approved extensions rather than
scope growth: 13B also switched `backend/app/api/v1/routes/readiness.py`
to call the extracted D4 helper and added the optional `tool_call_id`
parameter to `backend/app/observability/logging.py` (D14 note above);
13C added the tool-handler module `backend/app/mcp/tools.py` as planned
and extended `server.py`'s composition root for the three sibling
bundles `get_review_packet` needs (D3/D12 notes above); 13D was executed
as three reviewed sub-checkpoints — 13D.1 and 13D.2 test-only, and
13D.2-P0 a bounded production fix to `backend/scripts/run_mcp_server.py`
(D16 note above) — and distributed its tests across the directories
listed in D19's implementation note, not only `backend/tests/mcp/`. See
"Implementation record" below for the per-task commits.

### Explicitly out of scope for all of Phase 13

See D20.

## Consequences

- `docs/roadmap.md` gains a Phase 13 row and section, replacing the
  long-standing "Later phases | MCP exposure | Not yet defined"
  placeholder (this ADR's companion edit, performed by Task 13A itself).
- `docs/architecture.md` and `README.md` gain a concise Phase 13
  status/boundary summary, mirroring every prior phase's identical
  pattern.
- `docs/safety-and-scope.md` gains a dated Phase 13 addendum locking the
  local-stdio-only, read-only, non-actionable constraints this ADR
  defines, mirroring the Phase 6/8/9/10 addendum precedent.
- Every future Phase 13 task (13B–13E) requires its own
  approved plan before it begins, exactly as required for every phase from 5A onward.
- The permanent constraints in D2 (read-only-first), D6 (`HumanReview`
  authority), and D7 (`AuditEvent` authority) apply beyond Phase 13
  itself — any future phase that adds agent/tool capability must respect
  them without requiring a fresh ADR to restate them.
- This ADR does not itself authorize any task for
  13B–13E; each requires its own future approved plan.

## Implementation record (Task 13E, 2026-09-23)

This section records how the decision above was implemented. It adds no
new decision and rewrites none of the sections above; where
implementation reconciled a decision's original wording, the dated
implementation note sits directly under that decision (D3, D11, D12,
D14, D16, D19, and the 13E task-ownership entry).

### Task history

| Task | Scope | Commit | Status |
|---|---|---|---|
| 13A | Architecture/ADR lock (this ADR plus companion docs) | `96c023b` | Complete |
| 13B | MCP scaffold, process lifecycle, schemas, shared readiness extraction (`app/db/readiness.py`), `get_system_readiness`, `get_assessment` | `861cec2` | Complete |
| 13C | `list_assessments`, `get_review_packet`, `get_human_review_disposition`, `get_audit_history` | `dc3b728` | Complete |
| 13D.1 | Architecture boundary, read-only authority, adversarial/security hardening | `a436872` | Complete |
| 13D.2-P0 | MCP startup configuration-error sanitization (prerequisite to 13D.2) | `914f65b` | Complete |
| 13D.2 | Concurrency, lifecycle, session/UoW isolation, optional-dependency isolation, runtime error sanitization, six-tool stdio E2E, Postgres stdio `ReviewPacket` validation | `7e9e025` | Complete |
| 13D | Umbrella for 13D.1/13D.2-P0/13D.2 | — | **Closed** |
| 13E | Feature-branch documentation and integration closeout (this section and the companion `docs/roadmap.md`/`docs/architecture.md`/`README.md` reconciliation) | `844f01e` | Complete |
| PR #22 validation correction (not a numbered task) | Cross-platform typing fix to `backend/tests/unit/mcp/test_stdio_smoke.py`: two platform-dependent `type: ignore[arg-type]` comments replaced with `cast(TextIO, errlog)` so strict `mypy` passes identically on Windows and on Linux CI. Test-only; no capability, runtime, or scope change | `419587c` | Complete |
| Merge | Phase 13 merged to `main` via PR #22 (regular two-parent merge commit) | `8d08a30` | Merged; post-merge verified |

### Final capability

```
existing application/service layer (authoritative, unchanged)
        |
        v
thin app/mcp/ adapter (server.py composition root; tools.py handlers)
        |
        v
local stdio MCP server (backend/scripts/run_mcp_server.py subprocess)
        |
        v
approved local MCP client
```

A thin, local, stdio-only, read-only MCP adapter
(`backend/app/mcp/`, run via `backend/scripts/run_mcp_server.py`)
exposing exactly the six D5 tools — `get_system_readiness`,
`get_assessment`, `list_assessments` (default 50, minimum 1, maximum
200), `get_review_packet`, `get_human_review_disposition`,
`get_audit_history` — over the existing application-service layer, which
remains authoritative. Phase 13 adds no MCP mutation of any kind
(including no review creation, approve, reject, escalate, or modify), no
generic/shell execution, no arbitrary SQL or HTTP, no remote MCP
transport, no network listener, no frontend capability, no database
schema change or migration, no model-training/fine-tuning path, and no
authentication identity claim. Phase 13 introduces no network listener
and no new network or authentication boundary; the previously defined
authentication-revisit condition (D1) is not triggered by this scope.

**Authority and provenance, unchanged (D6/D7).** `HumanReview` remains
authoritative. MCP exposes read-only views of review history, the frozen
review-packet snapshot, and the current resolved human disposition; it
cannot approve, reject, escalate, modify, or complete a review, and it
accepts no `reviewer_id` for creating any review action — `reviewer_id`
appears in output only as existing historical data.
`Assessment.review_status`/`human_approved` remain frozen machine fields,
and the dashboard's `HumanDispositionSummary` remains the sole live
human-authority UI surface; MCP is not another review-authority surface.
MCP reads are logged operationally only (`mcp.server.started`,
`mcp.server.stopped`, `mcp.tool.completed`) and never create an
`AuditEvent`. No MCP output exposes broader provenance than the
corresponding approved HTTP/operator surface.

### Validation note

Dated evidence, not a long-lived contract. Phase 13's permanent
technical invariants were reconfirmed at feature-branch closeout and
again on merged `main`: exactly six registered MCP tools; 31 OpenAPI
paths; 22 registered and 22 documented public errors; one Alembic
migration head (`0cc3638bdbaa`, unchanged by Phase 13).

During feature-branch validation the complete backend suite passed
except one pre-existing, order-dependent test unrelated to Phase 13
(`test_api_and_cli_component_loggers_propagate_to_root_and_are_observed_by_caplog`).
Its cause — `backend/alembic/env.py`'s `fileConfig()` call disabling
already-created application loggers during in-process migrations — was
fixed by a separate, non-Phase-13 corrective task merged to `main` via
PR #21 (`d942eab`, merge `56e35fb`) before Phase 13's own merge. See
`docs/roadmap.md`'s Phase 13 "Known non-Phase-13 debt" note, which also
records the remaining pytest-only root-console echo as separate
test-harness debt.

**Post-merge verification (2026-09-23)** ran on `main` at PR #22's
regular two-parent merge commit
`8d08a30a94720533094ffcf7ea52be3e7eba46c3` and passed: the complete
backend suite (`uv run pytest`, one process) reported 2799 passed,
6 skipped (pre-existing opt-in live-provider and environment-dependent
symlink skips), and 0 failed; `uv run ruff check .`,
`uv run mypy backend` (Windows), and
`uv run mypy backend --platform linux` passed; the invariants above
held; the backend CI workflow on `main` was green; and the read-only
`architecture-reviewer`, `security-governance-reviewer`, and
`test-auditor` post-merge reviews each returned PASS.

### Residual Phase 13 limitations

This is the one authoritative location for these; other documents link
here rather than restating them. Each is an accepted, disclosed testing
or evidence limitation — none is a known vulnerability.

1. **No real concurrent PostgreSQL stress/load proof.** Concurrency
   isolation is proven in-process (no shared session, unit of work, or
   `tool_call_id` across overlapping calls); real-PostgreSQL behavior
   under pool exhaustion, lock contention, deadlock, or heavy concurrent
   transactions is not exercised. Real-Postgres MCP coverage is
   sequential.
2. **Duplicate JSON object keys are tested at the MCP SDK parser level
   only.** A supported MCP client serializes dictionaries and cannot
   represent duplicate keys, so this is a parser-level ambiguity proof
   routed through the application boundary, not a true supported-client
   stdio E2E.
3. **The real-PostgreSQL stdio `ReviewPacket` fixture has no analyst
   narrative.** There, `analyst_output` is absent and composition
   availability is `not_generated`; analyst-output mapping is covered
   elsewhere in-process.
4. **Optional-dependency isolation is environment-dependent to
   construct.** The isolated MCP-free environment is built offline by
   default; construction may skip when the required local tool/cache
   state is unavailable. Once the environment is constructed, no
   application assertion skips.
5. **Connection-refused timing varies by platform.** The
   unreachable-Postgres runtime test uses bounded timeouts rather than
   assuming a fixed failure latency.

Separately, and **not** Phase 13 capability limitations: the entry
point's broad `ModuleNotFoundError` classification (D11 note above), and
the pre-existing, non-Phase-13 debt recorded in `docs/roadmap.md`'s
Phase 13 "Known non-Phase-13 debt" note.
