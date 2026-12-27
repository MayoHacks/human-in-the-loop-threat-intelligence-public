# API v1 contract (Phase 3A)

The HTTP surface added in Phase 3A. See [`roadmap.md`](roadmap.md) for phase
scope, [`architecture.md`](architecture.md) for the layers beneath this, and
[`adr/0009-phase-3-split-application-layer-before-persistence.md`](adr/0009-phase-3-split-application-layer-before-persistence.md)
for the decision record.

**This is a local-development interface.** It has no authentication and is
not to be publicly bound, reverse-proxied, or tunnelled. As of Phase 10
Task 10B, this API installs a narrow, non-wildcard, local-development-only
CORS allow-list for the browser-based operator dashboard, per ADR-0018 D9
(`docs/adr/0018-define-phase-10-dashboard-architecture-and-
browser-trust-boundary.md`):

- **Allowed origins:** exactly `http://127.0.0.1:5173` and
  `http://localhost:5173` — no wildcard, no other origin, ever.
- **Allowed methods:** `GET, POST` (Task 10E.2 widened this from `GET`
  only, per a dated ADR-0018 D9 amendment — see that ADR for the full
  re-confirmation record). The one mutating verb, `POST`, is added
  exclusively so the already-existing `POST /api/v1/assessments/
  {assessment_id}/reviews` route (documented below) can be called from the
  dashboard; CORS itself does not restrict `POST` to that one path (CORS
  enforces origin/method/header shape only, never a specific route) — that
  restriction is, and remains, the frontend's own approved-mutation
  API-client and architecture-boundary-test responsibility. As of Task
  10E's full implementation, the dashboard's production application code
  exercises exactly that one mutating call — `HumanReview` submission via
  `POST /api/v1/assessments/{assessment_id}/reviews`, requiring explicit
  human confirmation and supporting only
  `APPROVED`/`REJECTED`/`ESCALATED` — and issues no request to this
  backend's other two pre-existing, already-unauthenticated
  review-lifecycle `POST` routes (`.../submit`, `.../reviews/start`) or to
  any `PUT`/`PATCH`/`DELETE` verb; reviewer identity remains a
  caller-supplied, unauthenticated string throughout.
- **Allowed request headers:** `Accept` and `Content-Type` only, never
  `*`. `Content-Type` is forward-provisioned for later read-only/mutation
  tasks (10D/10E) — it is not required by Task 10B's own bodyless-`GET`
  traffic. (The installed CORS middleware additionally, and
  unconditionally, permits the Fetch spec's own CORS-safelisted request
  headers — `Accept-Language` and `Content-Language` alongside the two
  above — since a browser already sends those without triggering a
  preflight in the first place; this is the underlying library's own
  behavior, not an explicit widening of this project's configured
  allow-list.)
- **Credentials:** `allow_credentials = False`. No cookie-based session
  exists anywhere in this API.

This allow-list is implemented as hard-coded constants in
`backend/app/api/app.py` (not settings/env-driven), covered by
`backend/tests/api/test_cors_policy.py`, and unreachable from a browser
running on any other origin. A request from outside this dev-only
loopback allow-list still receives an HTTP response (CORS governs whether
a browser script may *read* a cross-origin response, not whether the
server answers it at all) — see ADR-0018 D10 for the residual
blind-cross-origin-request risk this does and does not address.

## Endpoints

Every route, in every mode, answers only requests whose `Host` is `localhost`, `127.0.0.1` or `[::1]` (with an
optional port). Anything else gets `403 host_not_local`.

| Method | Path | Status | Response |
|---|---|---|---|
| GET | `/health` | 200 | liveness object |
| GET | `/ready` | 200/503 | readiness object |
| POST | `/api/v1/events` | 201 | `ObservedEventResponse` |
| GET | `/api/v1/events/{event_id}` | 200 | `ObservedEventResponse` |
| POST | `/api/v1/evidence` | 201 | `EvidenceItemResponse` |
| POST | `/api/v1/entities` | 201 | `SyntheticEntityResponse` |
| POST | `/api/v1/assessments` | 201 | `AssessmentDetailResponse` |
| GET | `/api/v1/assessments` | 200 | `list[AssessmentSummaryResponse]` |
| GET | `/api/v1/assessments/{assessment_id}` | 200 | `AssessmentDetailResponse` |
| POST | `/api/v1/assessments/{assessment_id}/submit` | 201 | `AuditEventResponse` |
| POST | `/api/v1/assessments/{assessment_id}/reviews/start` | 201 | `AuditEventResponse` |
| POST | `/api/v1/assessments/{assessment_id}/reviews` | 201 | `HumanReviewResponse` |
| GET | `/api/v1/assessments/{assessment_id}/reviews` | 200 | `list[HumanReviewResponse]` |
| GET | `/api/v1/assessments/{assessment_id}/audit-events` | 200 | `list[AuditEventResponse]` |
| GET | `/api/v1/assessments/{assessment_id}/review-packet` | 200 | `HumanReviewPacketResponse` |
| GET | `/api/v1/evaluation/dataset-manifests/{dataset_id}` | 200 | `DatasetManifestResponse` |
| GET | `/api/v1/evaluation/benchmark-runs/{benchmark_run_id}` | 200 | `BenchmarkRunDetailResponse` |
| GET | `/api/v1/evaluation/benchmark-runs` | 200 | `list[BenchmarkRunSummaryResponse]` |
| GET | `/api/v1/training-runs` | 200 | `list[TrainingRunSummaryResponse]` |
| GET | `/api/v1/training-runs/{training_run_id}` | 200 | `TrainingRunDetailResponse` |
| GET | `/api/v1/models` | 200 | `list[ModelManifestSummaryResponse]` |
| GET | `/api/v1/models/{model_id}` | 200 | `ModelManifestDetailResponse` |
| GET | `/api/v1/models/{model_id}/card` | 200 | `ModelCardResponse` |
| GET | `/api/v1/models/{model_id}/lifecycle` | 200 | `ModelLifecycleHistoryResponse` |
| POST | `/api/v1/models/{model_id}/inference` | 200 | `TrustedInferenceResponse` |
| GET | `/api/v1/evidence/corpora/{evidence_corpus_id}/documents` | 200 | `list[EvidenceDocumentResponse]` |
| GET | `/api/v1/evidence-bundles/{bundle_id}` | 200 | `EvidenceBundleResponse` |
| GET | `/api/v1/explanations/{explanation_id}` | 200 | `ExplanationPacketResponse` |
| GET | `/api/v1/review-packets/{packet_id}` | 200 | `HumanReviewPacketResponse` |
| GET | `/api/v1/retrieval-evaluation/runs/{run_id}/results` | 200 | `list[RetrievalEvaluationResultResponse]` |
| GET | `/api/v1/analyst/outputs/{output_id}` | 200 | `AnalystOutputResponse` |
| GET | `/api/v1/analyst/verification-results/{verification_id}` | 200 | `VerificationResultResponse` |
| GET | `/api/v1/analyst/packets/{packet_id}/generation-attempts` | 200 | `list[GenerationAttemptResponse]` |

This table now reflects the complete current OpenAPI surface — 31 paths,
mechanically pinned by
`backend/tests/api/test_http_health_and_openapi.py`'s exact-path-set
assertion, which also proves no path anywhere exposes `PUT`, `PATCH`, or
`DELETE`. (Task 11A, 2026-09-10, closed the previously-disclosed gap where
this table covered only Phase 3A's original rows plus the Task 10D.1
addition; every route below was already implemented in an earlier phase —
this is a documentation catch-up, not new capability.)

### `/health` vs `/ready`

Phase 12 Task 12D (ADR-0019 D9–D13) adds `GET /ready` alongside the
pre-existing `GET /health`, and the two are deliberately distinct signals:

- **`/health`** reports only process liveness — that the FastAPI process
  is running and answering requests. It has no repository, clock, or
  service dependency of any kind, and is unchanged by Phase 12.
- **`/ready`** reports whether the application's already-required local
  dependency layer is currently usable. In the in-memory repository-backend
  configuration there is no external dependency, so `/ready` is
  unconditionally ready. In the PostgreSQL-backed configuration
  (`REPOSITORY_BACKEND=postgres`), `/ready` performs a minimal, pure
  `SELECT 1`-shaped connectivity probe against the same session factory the
  rest of the API already reuses — never a second engine, never a fresh
  `DATABASE_URL` read. `/ready` never reflects business-state,
  `HumanReview` validation, assessment correctness, model-approval state,
  training readiness, or operational/mission readiness of any kind — only
  whether the process's already-configured local dependency layer is
  reachable right now.

`/ready` returns exactly one of two bodies: `{"status": "ready"}` with
`200` when the dependency layer is usable, or `{"status": "not_ready"}`
with `503` when it is not. This failure response deliberately does **not**
use the standard `code`/`message`/`details` public-error envelope
documented below (mirroring `/health`'s own plain-object precedent) — no
new registered public error code is introduced, and the existing 22-code
table is unchanged. On failure, the response body never contains a DSN,
host, username, password, raw SQL text, a raw driver exception, or a stack
trace — only the literal, generic `{"status": "not_ready"}` object.
`X-Request-ID` is present on both `/ready` responses (`200` and `503`)
like any other route, via the existing Task 12C correlation-id middleware
— no route-specific correlation logic exists in `/ready` itself. A timing
difference between the memory-mode and PostgreSQL-mode readiness responses
is not treated as a security concern in this project's local-only,
unauthenticated, single-developer-machine threat model (mirroring how ADR-
0017 D3/D4 records its own out-of-threat-model dismissals as a considered
decision, not an oversight).

The `review-packet` row above is a Phase 10 Task 10D.1 addition (ADR-0018
D17's "smallest possible read-only API addition" contingency). It returns
the exact same `HumanReviewPacketResponse` the pre-existing, packet_id-keyed
`GET /review-packets/{packet_id}` row below already returns (Phase 5A,
Task 5A-5) — no new DTO — resolved via the already-existing
`HumanReviewPacketRepository.get_for_assessment` (the packet with the
latest `created_at` for that assessment, ties broken by `packet_id`
ascending). A 404 `record_not_found` means either the assessment id is
unknown or no packet has yet been built for it — this route never
distinguishes the two, since it queries only the packet store by foreign
key and never separately checks assessment existence; neither case is an
error to hide. This route never requires a `HumanReview` to exist first,
and never consults `HumanReviewResponse.reviewed_packet_id` — that field
is a caller-supplied, retroactive record of which packet one past
reviewer looked at when deciding, not a live discovery mechanism, and
remains unsuited to that purpose.

The remaining rows above are every other route family added since Phase
3A, each **read-only except one bounded exception** (the single
`POST /models/{model_id}/inference` route), each already governed by its
own ADR, and each intentionally **not** callable from the browser
dashboard — the frontend's own production source calls only `/health`
plus the `/assessments`, `/assessments/{id}`, `/assessments/{id}/reviews`,
`/assessments/{id}/audit-events`, and `/assessments/{id}/review-packet`
routes documented above it:

- **`/api/v1/evaluation/*`** (Phase 4A, ADR-0011) — read-only; every
  dataset snapshot and benchmark run is produced out-of-band by CLI
  (`BuildDatasetSnapshot`/`RunBenchmark`), never via HTTP.
- **`/api/v1/training-runs*`, `/api/v1/models*`** (Phase 4B, ADR-0012) —
  read-only except the one bounded `POST /models/{model_id}/inference`
  route, which performs no lifecycle transition, no assessment mutation,
  and no external action — a pure, bounded, read-and-score operation over
  an already-`APPROVED_FOR_SYNTHETIC_EVALUATION` model. Every
  lifecycle-mutating action (train/evaluate/mark-candidate/approve/
  reject/retire) stays CLI-only.
- **`/api/v1/evidence/corpora/*/documents`, `/api/v1/evidence-bundles/*`,
  `/api/v1/explanations/*`, `/api/v1/retrieval-evaluation/*`** (Phase 5A,
  ADR-0013, Task 5A-5, decision W.5) — read-only; corpora, bundles,
  explanation packets, and retrieval-evaluation results are all produced
  out-of-band by CLI, never via HTTP. No free-text query parameter exists
  in any of these routes.
- **`/api/v1/review-packets/{packet_id}`** (Phase 5A, Task 5A-5) —
  read-only; the by-id sibling of the assessment-scoped
  `/assessments/{id}/review-packet` route above, same DTO, same
  read-only-with-respect-to-`HumanReview` guarantee — this route never
  mutates Phase 2 review state.
- **`/api/v1/analyst/*`** (Phase 6, ADR-0014, Task 6E) — `GET`-only;
  narrative generation is CLI-only
  (`backend/scripts/generate_analyst_narrative.py`), never triggered via
  HTTP; no route here ever mutates `AnalystRepositoryBundle` state.

### Deliberate omissions

- **No `PUT`, `PATCH`, or `DELETE` anywhere.** Assessments are created and
  read; state changes happen only by appending a `HumanReview`. Nothing in
  the API can mutate a stored assessment.
- **No combined create-and-approve endpoint.** Creation and human approval
  are separate calls by design — a single call that did both would be
  autonomous approval regardless of what the schema permits.
- **No `GET /api/v1/events` list route** — out of Phase 3A scope.
- **No seed endpoint**, public or administrative. See "Runtime data" in
  [`architecture.md`](architecture.md).

## Two-step data flow

Source events and assessments are separate concepts, so ingestion and
assessment creation are separate operations:

1. `POST /api/v1/events` (plus `/evidence`, `/entities`) stores the
   canonical synthetic source records.
2. `POST /api/v1/assessments` references a stored `source_event_id`. It
   never accepts an inline event payload.

This means one event can support multiple assessments or ruleset versions,
evidence stays independently retrievable, payloads are not duplicated into
every assessment, and — since Phase 3A has no transactions — the two
operations stay independently retryable.

## Synthetic-data gate

Every ingestion endpoint requires `provenance.origin_type ==
"synthetic_generator"` with a populated `generation_metadata` (generator
name, version, seed, generation timestamp). Anything else is rejected with
`422 synthetic_data_violation`.

**This is an attestation gate, not verification.** It proves the payload
*claims* a named generator run; it does not prove the content is genuinely
synthetic. `is_synthetic` is typed `Literal[True]` on every domain model, so
checking that field would be a no-op, and `reject_real_data_indicators`
(`app/schemas/validators.py`) is an explicitly heuristic PII/format guard
that cannot tell whether a fictional name resembles a real organization.

## DTO strategy

Request and response DTOs are fully separate from domain models, under
`app/api/v1/schemas/`, with explicit mapping in `app/api/v1/mappers/`.

- No domain model appears in any request or response schema — not as a field
  type, not nested, not as a base class.
- Response bodies are composed only from other API DTOs.
- Representations are endpoint-specific (summary vs detail vs review vs
  audit), not one universal model.
- No transport or serialization logic lives on a domain model.
- Mapping never uses `model_construct()`, so domain validators always run.

**One bounded exception:** DTOs reuse the domain `StrEnum` value
vocabularies (`RiskTier`, `ReviewStatus`, `AuditAction`, …) rather than
mirroring them. They are stable value vocabularies, not models, and
duplicating twelve of them would create a silent drift surface with no real
decoupling benefit. The tradeoff is explicit: adding a domain enum member
changes the API contract without a compile-time signal.

Responses deliberately expose `is_synthetic`, `review_status`, and
`human_approved` — these are safety-relevant signals for a human reviewer,
not internal details. A client can never mistake a pending assessment for an
approved one. No autonomous-action, targeting, weapons-employment, or
response-execution field exists anywhere in the API.

## Error envelope

Every error returns the same shape:

```json
{ "code": "record_not_found", "message": "...", "details": null }
```

| Code | Status | Meaning |
|---|---|---|
| `record_not_found` | 404 | No record with that identifier |
| `duplicate_identifier` | 409 | Identifier already exists |
| `assessment_already_finalized` | 409 | Latest disposition is terminal |
| `terminal_review_conflict` | 409 | A concurrent request recorded a conflicting terminal review for this assessment first (the database-level partial unique index enforcing at most one terminal `HumanReview` per assessment, ADR-0017 Task 9C) |
| `non_monotonic_review_timestamp` | 409 | `reviewed_at` not strictly after the previous review |
| `invalid_assessment_revision` | 422 | Revision changes evidence/entity linkage or reuses the id |
| `synthetic_data_violation` | 422 | Provenance is not generator-attributed |
| `model_not_approved` | 409 | The referenced model is not currently `APPROVED_FOR_SYNTHETIC_EVALUATION` |
| `holdout_access_not_authorized` | 403 | The requested scenario belongs to the reserved `HOLDOUT` evaluation split, which no caller is authorized to access |
| `scenario_not_in_snapshot` | 422 | The requested scenario id does not belong to the named dataset snapshot |
| `inference_feature_set_mismatch` | 422 | The requested dataset snapshot's feature/label contract does not match the approved model's own manifest |
| `artifact_not_found` | 404 | No model artifact exists at the resolved reference |
| `trusted_loader_failure` | 500 | A registered model artifact failed trust verification (tampering, corruption, an unexpected shape, or a manifest mismatch) — a server-side integrity problem, never the caller's fault |
| `dataset_snapshot_integrity_error` | 500 | A requested dataset snapshot's regenerated checksum or generator version no longer matches its stored manifest |
| `checksum_integrity_error` | 500 | A persisted evidence record's recomputed content checksum no longer matches its stored value |
| `ownership_integrity_error` | 500 | A persisted retrieval/evidence-bundle record's ownership references are inconsistent with the aggregate it belongs to |
| `explanation_aggregate_error` | 500 | A persisted explanation packet's component records do not match its declared explanation kind |
| `reviewed_packet_ownership_error` | 422 | The supplied `reviewed_packet_id` does not belong to the assessment being reviewed |
| `reviewed_packet_repository_unavailable` | 500 | A supplied `reviewed_packet_id` could not be validated in this deployment |
| `validation_error` | 422 | Input validation failed |
| `domain_error` | 400 | Other domain-rule violation |
| `internal_error` | 500 | Unexpected failure |

This table now reflects every registered public error code (Task 11A,
2026-09-10) — every code above already existed from an earlier phase;
none was introduced by this documentation-only closeout. As with every
other row, none of the newly-documented codes exposes SQL text, a
constraint or index name, a Python exception class name, a module path,
or any other internal implementation detail — each description states
only the bounded, public meaning, exactly as the underlying handlers
themselves already restrict what a client ever receives.

`validation_error` covers input validation caught at the FastAPI request
boundary *and* validation raised deeper during domain-model construction
(for example a missing `rationale`, or a missing `escalation_reason` on an
ESCALATED decision). Both produce one consistent contract rather than the
latter surfacing as an opaque 500.

Error bodies never carry a stack trace, Python exception class name, module
path, or repository internals. Validation `details` are sanitised to `loc`,
`msg`, and `type` only — pydantic's `url`, `ctx`, and `input` are stripped,
so raw request content is not echoed back.

## Review workflow notes

- `reviewed_at` comes from the injected clock. A second disposition is legal
  only after an `escalated` one, and must be strictly later than the
  previous review, or it returns `409 non_monotonic_review_timestamp`.
- A `modified` disposition never mutates the original assessment. It carries
  a whole new `Assessment` inside the `HumanReview`; the original stays
  byte-for-byte unchanged and independently retrievable, and the revision is
  not separately stored as a top-level assessment.
- **`reviewer_id` is caller-asserted and unverified** while authentication is
  deferred. A review recorded through this API is not evidence that a
  specific human made the decision. ADR-0009 records this as an accepted
  residual risk with a revisit trigger.

## Network routes (Phase 18)

Seven routes under `/api/v1/network`, authorized by the ADR-0018 amendments of 2026-11-22 (18E), 2026-11-23
(18F), and 2026-11-24 (18H) and governed by ADR-0030. They serve the local network data written by the import,
baseline, and assessment commands and by the report route (`docs/local-network-data.md`). **Six are read-only
`GET` routes; the two writes are `POST .../reports`, which creates a local report, and `POST /api/v1/network/labels`,
which applies one action to a device's name.** Nothing in these seven routes scans, probes,
or sends anything. In `active` mode there are also scan routes under `/api/v1/network/scan` (ADR-0032; the trust
rules are in the ADR-0018 amendment of 2026-11-28).

| Route | Returns |
|---|---|
| `GET /api/v1/network/mode` | `{"mode": "off" \| "passive" \| "active"}`; answers in every mode. |
| `GET /api/v1/network/imports` | The stored import manifests, newest first (an empty list if none). |
| `GET /api/v1/network/imports/{import_id}` | One import: manifest, assets (at most 2,000, with `total_assets` and `truncated`), their services, and the recorded traceroute links. `import_id` is the 64-character SHA-256 the import command prints. |
| `GET /api/v1/network/imports/{import_id}/assessment` | The assessment saved by `assess_network_observations --save`: when it was made, the snapshot dates, the baseline used, the inputs that were missing, the rule versions, coverage counts, and per asset the inferred device type, statuses, findings (rule, confidence, evidence), and notes. Nothing is computed per request. `404 assessment_not_found` if none was saved. |
| `POST /api/v1/network/imports/{import_id}/reports` | Creates one report. Body: `{"asset_id", "categories", "note", "include_label"}` (the last optional, default `false`) and nothing else (unknown fields are refused). The server copies the evidence from the saved assessment. `201` with the report. |
| `GET /api/v1/network/imports/{import_id}/labels` | The names that apply to that import's devices (19I): for each device with any history its `name` (or `null` after a clear), `locked`, `sequence`, `set_at`, `locked_at`, `identified_by` (`hardware_address` or `address`), `link_available`, and the `history` of actions; plus `unmatched_labels`, the count of names kept by hardware address that match no device in this import. Never the hardware address or the address the name is kept under. |
| `POST /api/v1/network/labels` | One action on one device's name. Body: `{"import_id", "asset_id", "action", "name", "based_on", "confirm_unlock"}` and nothing else. `action` is `set` (needs `name`), `lock`, `unlock` (needs `confirm_unlock: true`), `clear`, or `link` (moves a name set by address onto the device's hardware address). `based_on` is the `sequence` the person last saw (0 for a device with no name yet). `200` with the device's new view. |
| `GET /api/v1/network/imports/{import_id}/reports` | The import's reports, newest first, as summaries (at most 200). |
| `GET /api/v1/network/imports/{import_id}/reports/{report_id}` | One report as JSON, or with `?format=markdown` the Markdown export as a file attachment. A report carries `status_words` (the status as "possible match" or "no known issues as of <date>", never "vulnerable" or "safe") and, when it shows content derived from KEV, NVD, or EPSS, the whole data notice in `data_notice`. |

- With `NETWORK_DISCOVERY_MODE` unset or `off`, every data route (including the report routes) returns
  `404 network_discovery_disabled` and no network data is served. `passive` and `active` serve the data; an
  unknown value fails application startup.
- An unknown or malformed `import_id` or `report_id` returns `404` (`import_not_found`, `report_not_found`); the
  value is never used as a path.
- A directory or file that fails the safety checks (a symlink, an in-repository directory other than the ignored
  default, invalid or oversized records, a report that does not hash to its name) returns
  `503 network_data_unavailable` with fixed text, never a path or content.
- Every response carries `Cache-Control: no-store`. The CORS allow-list is unchanged (`GET` and `POST` are already
  allowed, for the review route).
- The report `POST` is checked **before its body is read**: the mode, a `application/json` content type (`415
  report_unsupported_media_type`), and a body of at most 16 KiB (`413 report_too_large`; a streamed body is cut off
  at the limit). Then: a device that is not in the saved assessment, a category the device does not have, or
  nothing chosen and no note is `422 report_invalid`; no saved assessment is `404 assessment_not_found`; more than
  200 reports for an import is `409 report_limit_reached`; a failed write is `503 report_not_saved`. A note is at
  most 2,000 characters.
- The label `POST` is checked the same way before its body is read (`415 label_unsupported_media_type`, `413
  label_too_large`, 16 KiB). A bad name or a step the state does not allow is `422 label_invalid`; changing or
  clearing a locked name is `409 label_locked`; a write based on an older view is `409 label_stale` with the
  refreshed view in `details.current`; the event, device, or file caps are `409 label_limit_reached`; a failed
  write is `503 label_not_saved`. Every message is fixed text. A name is at most 80 characters and is refused,
  never changed, if it is empty, has a space at either end, or holds a control, invisible, or text-direction
  character. With `include_label: true` a report copies the device's current name (`label: {name, as_of}`); the
  browser never supplies one.
- There is no route to edit or delete a report or a name, and no `PUT`, `PATCH`, or `DELETE` anywhere in the network
  routes. Reports are append-only files.
- The response fields are an explicit allow-list: no raw file text, no filesystem path, no attestation text, and a
  MAC address only if the import kept it (the label routes never return one).
- Each asset in `GET /api/v1/network/imports/{import_id}` has `mac_address` and `mac_vendor` (the maker Nmap
  reported for that address, or `null`). No other route returns either.
