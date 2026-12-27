# Audit events

Every meaningful transition in the assessment lifecycle produces an
`AuditEvent` (`app.schemas.audit.AuditEvent`). The audit trail is
append-only from the domain workflow's perspective (ADR-0004): the seven
assessment lifecycle events and later application events are constructed
through `app.audit.service.record_event()`; `GENERATED` is constructed by the
synthetic scenario generator. PostgreSQL persistence exists; ADR-0010's migration
`f67b4e782d5f` installs database triggers that reject `UPDATE`, `DELETE`, and
`TRUNCATE` on `audit_events`. The in-memory `app.audit.log.AuditLog` remains a
frozen Pydantic model backed by a tuple with a single `appended()` method.

## Fields every event preserves

| Field | Meaning |
|---|---|
| `event_id` | Unique identifier (fresh UUID per event) |
| `action` | The `AuditAction` enum value -- see the table below |
| `occurred_at` | UTC timestamp (rejected if naive or non-UTC) |
| `actor` | The specific actor's identifier (a reviewer id, or an engine name) |
| `actor_type` | The kind of actor; examples include `"scoring_engine"`, `"human_reviewer"`, `"system"`, and `"synthetic_data_generator"` |
| `subject_type` / `subject_id` | For the seven assessment lifecycle events, `"Assessment"` / the assessment's `assessment_id`; later actions use the subject types listed below |
| `previous_state` / `new_state` | Optional action-specific state values; the seven assessment lifecycle events use the vocabulary below |
| `reason` | A short summary -- the review rationale, escalation reason, or a fixed system-generated sentence |
| `ruleset_version` | Optional version context; assessment events carry the scoring ruleset version, while later events may carry a predictor or retriever version |
| `details` | Optional catch-all `dict[str, str]` for action-specific context, including related record IDs and bounded metadata |
| `provenance` | Optional provenance; for the original assessment lifecycle events it is forwarded for system-originated creation/submission and absent on human-originated events |

For the seven assessment lifecycle events, `previous_state`/`new_state` use a
small vocabulary (constants in `app.audit.service`): `pending`, `awaiting_review`, `in_review`, `approved`,
`modified`, `rejected`, `escalated`.

## The seven assessment lifecycle event types

| # | Event | `AuditAction` | Emitted by | `actor_type` | `previous_state` → `new_state` |
|---|---|---|---|---|---|
| 1 | Assessment created | `CREATED` | `orchestration.pipeline.create_assessment()` | `scoring_engine` | `None → pending` |
| 2 | Submitted for review | `SUBMITTED_FOR_REVIEW` | `orchestration.pipeline.submit_for_review()` | caller-supplied | `pending → awaiting_review` |
| 3 | Review started | `REVIEW_STARTED` | `review.workflow.start_review()` (via `orchestration.pipeline.begin_review()`) | `human_reviewer` | `awaiting_review → in_review` |
| 4 | Assessment approved | `APPROVED` | `orchestration.pipeline.review_assessment()` | `human_reviewer` | `in_review → approved` |
| 5 | Assessment modified | `MODIFIED` | `orchestration.pipeline.review_assessment()` | `human_reviewer` | `in_review → modified` |
| 6 | Assessment rejected | `REJECTED` | `orchestration.pipeline.review_assessment()` | `human_reviewer` | `in_review → rejected` |
| 7 | Assessment escalated | `ESCALATED` | `orchestration.pipeline.review_assessment()` | `human_reviewer` | `in_review → escalated` |

These seven wrappers call `app.audit.service.record_event()` as the
assessment-event construction path under ADR-0004. `AuditAction` also retains `GENERATED`
(the synthetic-data generator producing a whole `Scenario` bundle -- a
distinct concept from domain-lifecycle `CREATED`), and the Phase 1
placeholders `SCORED`/`REVIEWED`, unused by the seven-event assessment list
but not removed.

## Actions added by later phases

This table covers every `AuditAction` enum value beyond the seven assessment
lifecycle events, including retained values that predate later phases. Some
are reserved with no current emitter; subject types and emitting services
below reflect the implementation on `main`.

| `AuditAction` | Subject type | Emitter / status |
|---|---|---|
| `GENERATED` | `Scenario` | `scenario_generator.generate_scenario` in `backend/synthetic_data/generators/scenario_generator.py`; records synthetic scenario generation, distinct from assessment creation. |
| `VALIDATED` | — | No current emitter; reserved enum value. |
| `VALIDATION_FAILED` | — | No current emitter; reserved enum value. |
| `SCORED` | — | Unused Phase 1 placeholder; no current emitter. |
| `REVIEWED` | — | Unused Phase 1 placeholder; no current emitter. |
| `BENCHMARK_RUN_RECORDED` | `BenchmarkRun` | `RunBenchmark` in `app.services.evaluation`. |
| `EVIDENCE_CORPUS_REGISTERED` | `EvidenceCorpusManifest` | `RegisterEvidenceCorpus` in `app.services.evidence_corpus`. |
| `RETRIEVAL_RUN_EXECUTED` | — | No current emitter; successful persisted retrieval emits `EVIDENCE_BUNDLE_CREATED`. |
| `EVIDENCE_BUNDLE_CREATED` | `EvidenceBundle` | `CreateEvidenceBundleForScenario` in `app.services.retrieval`. |
| `EXPLANATION_GENERATED` | `ExplanationPacket` | `ExplainTrustedPrediction` and `ExplainDeterministicAssessment` in `app.services.explanation`. |
| `HUMAN_REVIEW_PACKET_BUILT` | `HumanReviewPacket` | `BuildHumanReviewPacket` in `app.services.review_packet`. |
| `RETRIEVAL_BENCHMARK_RUN` | `RetrievalBenchmarkRun` | `RunRetrievalBenchmark` in `app.services.retrieval_evaluation`. |
| `ANALYST_GENERATION_ATTEMPT_SUCCEEDED` | `GenerationAttempt` | `GenerateAnalystNarrative`, via `app.audit.analyst_events`. |
| `ANALYST_GENERATION_ATTEMPT_FAILED` | `GenerationAttempt` | `GenerateAnalystNarrative`, via `app.audit.analyst_events`. |
| `ANALYST_VERIFICATION_RECORDED` | `VerificationResult` | `GenerateAnalystNarrative`, via `app.audit.analyst_events`. |
| `MODEL_LIFECYCLE_TRANSITIONED` | `ModelManifest` | `MarkModelCandidate`, `RequestModelApproval`, `RejectModel`, and `RetireModel` in `app.services.training`. |

## Example: a full lifecycle trail

For one assessment approved on first review, `AuditLog.events` holds
exactly four entries in this order: `CREATED` → `SUBMITTED_FOR_REVIEW` →
`REVIEW_STARTED` → `APPROVED`, each with a strictly increasing
`occurred_at` and the same `subject_id` and `ruleset_version` throughout.
See `backend/tests/integration/test_assessment_lifecycle.py` for the
executable version of this example, including the REJECTED/ESCALATED/
MODIFIED variants.
