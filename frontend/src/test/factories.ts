import type { AuditEvent } from "../api/audit";
import type {
  AnalysisClaim,
  AnalystNarrativeSegment,
  AnalystOutput,
  ClaimEvidenceLink,
  EvidenceCitation,
  HumanReviewPacket,
  VerificationCheckResult,
  VerificationResult,
} from "../api/reviewPacket";

/**
 * Small, typed test-fixture builders for the `HumanReviewPacket` DTO family
 * and `AuditEvent` -- one `make<Thing>(overrides?)` per DTO, each returning
 * a fully-populated, realistic default merged with `overrides`. A
 * convenience layer only, to reduce hand-written-literal duplication across
 * this checkpoint's component test files -- not a generic fixture framework
 * (ADR-0018 D18). Mirrors the existing per-test-file `function review(
 * overrides)` builder convention already used by `HumanDispositionSummary.
 * test.tsx`/`AssessmentDetailPage.test.tsx`, just hoisted to one shared
 * module since this checkpoint's component family shares far more fixture
 * surface across files than either of those did.
 */

export function makeAuditEvent(overrides: Partial<AuditEvent> = {}): AuditEvent {
  return {
    event_id: "aaaaaaaa-0000-0000-0000-000000000001",
    action: "assessment_created",
    occurred_at: "2026-09-01T12:00:00Z",
    actor: "ingestion-service",
    actor_type: "system",
    subject_type: "assessment",
    subject_id: "11111111-1111-1111-1111-111111111111",
    previous_state: null,
    new_state: "pending",
    reason: null,
    ruleset_version: "ruleset-v1",
    details: {},
    is_synthetic: true,
    provenance: null,
    ...overrides,
  };
}

export function makeAnalysisClaim(overrides: Partial<AnalysisClaim> = {}): AnalysisClaim {
  return {
    claim_id: "cccccccc-0000-0000-0000-000000000001",
    claim_type: "behavioral_pattern",
    claim_text: "Elevated synthetic communication frequency observed across sample nodes.",
    support_level: "moderate",
    supporting_citation_ids: ["dddddddd-0000-0000-0000-000000000001"],
    contradicting_citation_ids: [],
    has_sufficient_support: true,
    insufficient_support_reason: null,
    generator_id: "claim-generator",
    generator_version: "1.0.0",
    dataset_snapshot_id: "snapshot-1",
    scenario_id: "scenario-1",
    assessment_id: "11111111-1111-1111-1111-111111111111",
    is_synthetic: true,
    provenance: {},
    ...overrides,
  };
}

export function makeEvidenceCitation(overrides: Partial<EvidenceCitation> = {}): EvidenceCitation {
  return {
    citation_id: "dddddddd-0000-0000-0000-000000000001",
    chunk_id: "eeeeeeee-0000-0000-0000-000000000001",
    document_id: "ffffffff-0000-0000-0000-000000000001",
    quoted_excerpt: "Synthetic log entry indicating repeated contact attempts.",
    source_chunk_checksum: "checksum-1",
    retrieval_score: 0.72,
    classification: "synthetic_open_source",
    is_synthetic: true,
    created_at: "2026-09-01T11:00:00Z",
    provenance: {},
    ...overrides,
  };
}

export function makeClaimEvidenceLink(
  overrides: Partial<ClaimEvidenceLink> = {},
): ClaimEvidenceLink {
  return {
    link_id: "11111111-2222-0000-0000-000000000001",
    claim_id: "cccccccc-0000-0000-0000-000000000001",
    citation_id: "dddddddd-0000-0000-0000-000000000001",
    relationship: "supports",
    link_version: "1.0.0",
    is_synthetic: true,
    created_at: "2026-09-01T11:05:00Z",
    provenance: {},
    ...overrides,
  };
}

export function makeAnalystNarrativeSegment(
  overrides: Partial<AnalystNarrativeSegment> = {},
): AnalystNarrativeSegment {
  return {
    segment_id: "22222222-3333-0000-0000-000000000001",
    sequence_index: 0,
    segment_kind: "summary",
    text: "Synthetic narrative summary of the composed claims and evidence.",
    cited_citation_ids: ["dddddddd-0000-0000-0000-000000000001"],
    ...overrides,
  };
}

export function makeAnalystOutput(overrides: Partial<AnalystOutput> = {}): AnalystOutput {
  return {
    output_id: "33333333-4444-0000-0000-000000000001",
    schema_version: "1.0.0",
    human_review_packet_id: "77777777-8888-0000-0000-000000000001",
    attempt_id: "55555555-6666-0000-0000-000000000001",
    segments: [makeAnalystNarrativeSegment()],
    should_abstain: false,
    abstention_reason_codes: [],
    uncertainty_lower: 0.4,
    uncertainty_upper: 0.6,
    provider_id: "synthetic-provider",
    provider_adapter_version: "1.0.0",
    provider_model_id: "synthetic-model",
    prompt_id: "prompt-1",
    prompt_version: "1.0.0",
    context_builder_version: "1.0.0",
    generator_id: "analyst-generator",
    generator_version: "1.0.0",
    input_context_hash: "hash-input-1",
    normalized_output_hash: "hash-output-1",
    finish_reason: "stop",
    provider_request_id: "req-1",
    token_usage_prompt: 100,
    token_usage_completion: 50,
    token_usage_total: 150,
    latency_ms: 250,
    is_synthetic: true,
    provenance: {},
    created_at: "2026-09-01T12:00:00Z",
    disclosure: "Synthetic, non-operational analyst output for research purposes only.",
    checksum: "checksum-analyst-1",
    ...overrides,
  };
}

export function makeVerificationCheckResult(
  overrides: Partial<VerificationCheckResult> = {},
): VerificationCheckResult {
  return {
    check_id: "check-citation-support",
    passed: true,
    is_deterministically_checkable: true,
    detail: "All cited citation ids resolve to citations present in the packet.",
    ...overrides,
  };
}

export function makeVerificationResult(
  overrides: Partial<VerificationResult> = {},
): VerificationResult {
  return {
    verification_id: "66666666-7777-0000-0000-000000000001",
    analyst_output_id: "33333333-4444-0000-0000-000000000001",
    verifier_id: "deterministic-verifier",
    verifier_version: "1.0.0",
    checks: [makeVerificationCheckResult()],
    overall_status: "passed",
    is_synthetic: true,
    provenance: {},
    created_at: "2026-09-01T12:05:00Z",
    disclosure: "Deterministic verification output; not an operational validity judgment.",
    checksum: "checksum-verification-1",
    ...overrides,
  };
}

export function makeHumanReviewPacket(
  overrides: Partial<HumanReviewPacket> = {},
): HumanReviewPacket {
  return {
    packet_id: "77777777-8888-0000-0000-000000000001",
    schema_version: "1.0.0",
    dataset_snapshot_id: "snapshot-1",
    scenario_id: "scenario-1",
    assessment_id: "11111111-1111-1111-1111-111111111111",
    explanation_id: "88888888-9999-0000-0000-000000000001",
    evidence_bundle_id: "99999999-aaaa-0000-0000-000000000001",
    explanation_kind: "claims_and_evidence",
    raw_probability: 0.55,
    calibrated_probability: 0.6,
    risk_score: 0.62,
    risk_tier: "high",
    threshold: 0.5,
    should_abstain: false,
    abstention_reason_codes: [],
    uncertainty_lower: 0.5,
    uncertainty_upper: 0.7,
    supporting_evidence_count: 1,
    contradicting_evidence_count: 0,
    missing_evidence_indicators: false,
    baseline_vs_trained_comparison: null,
    model_version: "rule-based-v1",
    ruleset_version: "ruleset-v1",
    is_synthetic: true,
    decision: null,
    reviewer_id: null,
    rationale: null,
    decided_at: null,
    created_at: "2026-09-01T12:00:00Z",
    disclosure: "Synthetic, non-operational review packet composed for research purposes only.",
    checksum: "checksum-packet-1",
    provenance: {},
    claims: [makeAnalysisClaim()],
    citations: [makeEvidenceCitation()],
    links: [makeClaimEvidenceLink()],
    analyst_output: makeAnalystOutput(),
    verification_result: makeVerificationResult(),
    analyst_composition_availability: "available",
    current_human_review: null,
    ...overrides,
  };
}
