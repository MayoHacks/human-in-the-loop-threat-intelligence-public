"""Minimal valid-instance builders for schema unit tests.

Each factory accepts keyword overrides so individual tests can construct
a deliberately invalid variant while keeping every other field valid.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.schemas import (
    AffiliationStance,
    Assessment,
    AuditAction,
    AuditEvent,
    ConfidenceStatement,
    CorroborationStatus,
    EntityType,
    EventCategory,
    EvidenceItem,
    EvidenceReliability,
    EvidenceType,
    GenerationMetadata,
    HumanReview,
    ObservedEvent,
    Provenance,
    ProvenanceOrigin,
    ReviewStatus,
    RiskTier,
    SourceFormat,
    SourceRecord,
    SyntheticEntity,
    UncertaintyLevel,
    UncertaintyStatement,
)
from app.schemas.claims import (
    HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
    AnalysisClaim,
    ClaimEvidenceLink,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceDocumentType,
    EvidentiaryStance,
    ExplanationKind,
    FictionalSourceCategory,
    RetrievalRelevanceLabel,
    RetrievalRunStatus,
)
from app.schemas.evidence_corpus import (
    ChunkingConfig,
    EvidenceChunk,
    EvidenceCorpusManifest,
    EvidenceDocument,
)
from app.schemas.retrieval import (
    EVIDENCE_BUNDLE_DISCLOSURE_TEXT,
    EvidenceBundle,
    RankedEvidenceItem,
    RetrievalConfiguration,
    RetrievalFilterSpecification,
    RetrievalRun,
)
from app.schemas.retrieval_evaluation import (
    RETRIEVAL_EVALUATION_DISCLOSURE_TEXT,
    RetrievalEvaluationResult,
    RetrievalGroundTruthLabel,
)

SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)


def make_provenance(**overrides: Any) -> Provenance:
    defaults: dict[str, Any] = {
        "source_system": "test-fixture",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return Provenance(**defaults)


def make_generator_provenance(**overrides: Any) -> Provenance:
    defaults: dict[str, Any] = {
        "source_system": "operation-tabletop-generator",
        "source_id": "fixture-1",
        "retrieved_or_ingested_at": SAMPLE_TIME,
        "origin_type": ProvenanceOrigin.SYNTHETIC_GENERATOR,
        "generation_metadata": GenerationMetadata(
            generator_name="operation-tabletop-generator",
            generator_version="0.1.0",
            seed=42,
            generated_at=SAMPLE_TIME,
        ),
    }
    defaults.update(overrides)
    return Provenance(**defaults)


def make_entity(**overrides: Any) -> SyntheticEntity:
    defaults: dict[str, Any] = {
        "entity_type": EntityType.ORGANIZATION,
        "affiliation": AffiliationStance.NEUTRAL,
        "display_name": "Meridian Logistics Corp",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return SyntheticEntity(**defaults)


def make_source_record(**overrides: Any) -> SourceRecord:
    defaults: dict[str, Any] = {
        "source_format": SourceFormat.STRUCTURED,
        "collected_at": SAMPLE_TIME,
        "raw_content": "Fixture raw content.",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return SourceRecord(**defaults)


def make_observed_event(**overrides: Any) -> ObservedEvent:
    defaults: dict[str, Any] = {
        "category": EventCategory.FORCE_PROTECTION_ANOMALY,
        "occurred_at": SAMPLE_TIME,
        "observed_at": SAMPLE_TIME,
        "summary": "Fixture event summary.",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return ObservedEvent(**defaults)


def make_evidence_item(**overrides: Any) -> EvidenceItem:
    defaults: dict[str, Any] = {
        "evidence_type": EvidenceType.DIRECT_OBSERVATION,
        "reliability": EvidenceReliability.MEDIUM,
        "corroboration_status": CorroborationStatus.UNCORROBORATED,
        "content": "Fixture evidence content.",
        "collected_at": SAMPLE_TIME,
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return EvidenceItem(**defaults)


def make_confidence(**overrides: Any) -> ConfidenceStatement:
    defaults: dict[str, Any] = {"score": 0.5, "basis": "Fixture basis."}
    defaults.update(overrides)
    return ConfidenceStatement(**defaults)


def make_uncertainty(**overrides: Any) -> UncertaintyStatement:
    defaults: dict[str, Any] = {
        "level": UncertaintyLevel.MODERATE,
        "rationale": "Fixture rationale.",
    }
    defaults.update(overrides)
    return UncertaintyStatement(**defaults)


def make_assessment(**overrides: Any) -> Assessment:
    defaults: dict[str, Any] = {
        "subject_entity_ids": [],
        "evidence_ids": [],
        "risk_score": 0.4,
        "risk_tier": RiskTier.MODERATE,
        "confidence": make_confidence(),
        "uncertainty": make_uncertainty(),
        "narrative": "Fixture narrative.",
        "generated_at": SAMPLE_TIME,
        "model_version": "0.1.0",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return Assessment(**defaults)


def make_human_review(**overrides: Any) -> HumanReview:
    defaults: dict[str, Any] = {
        "assessment_id": uuid4(),
        "reviewer_id": "analyst-1",
        "decision": ReviewStatus.APPROVED,
        "rationale": "Fixture rationale.",
        "reviewed_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return HumanReview(**defaults)


def make_audit_event(**overrides: Any) -> AuditEvent:
    defaults: dict[str, Any] = {
        "action": AuditAction.CREATED,
        "occurred_at": SAMPLE_TIME,
        "actor": "test-fixture",
        "actor_type": "system",
        "subject_type": "ThreatEvent",
        "subject_id": uuid4(),
    }
    defaults.update(overrides)
    return AuditEvent(**defaults)


# --- Phase 5A: evidence-corpus / retrieval foundation (ADR-0013) ---


def make_evidence_document(**overrides: Any) -> EvidenceDocument:
    defaults: dict[str, Any] = {
        "evidence_document_id": uuid4(),
        "evidence_corpus_id": uuid4(),
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "document_type": EvidenceDocumentType.OBSERVATION_REPORT,
        "source_category": FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        "document_timestamp": SAMPLE_TIME,
        "content": "Fixture evidence-document content describing a fictional scenario.",
        "evidentiary_stance": EvidentiaryStance.NEUTRAL,
        "reliability": EvidenceReliability.MEDIUM,
        "content_checksum": "deadbeef",
        "schema_version": "evidence-document-v1",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return EvidenceDocument(**defaults)


def make_evidence_chunk(**overrides: Any) -> EvidenceChunk:
    defaults: dict[str, Any] = {
        "evidence_chunk_id": uuid4(),
        "evidence_document_id": uuid4(),
        "evidence_corpus_id": uuid4(),
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "chunk_index": 0,
        "start_char": 0,
        "end_char": 20,
        "content": "Fixture chunk content.",
        "document_timestamp": SAMPLE_TIME,
        "source_category": FictionalSourceCategory.FIELD_SENSOR_NETWORK,
        "content_checksum": "deadbeef",
        "schema_version": "evidence-document-v1",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return EvidenceChunk(**defaults)


def make_evidence_corpus_manifest(**overrides: Any) -> EvidenceCorpusManifest:
    defaults: dict[str, Any] = {
        "manifest_id": uuid4(),
        "dataset_snapshot_id": uuid4(),
        "scenario_ids": [uuid4()],
        "generator_id": "evidence-corpus-generator",
        "generator_version": "0.1.0",
        "generator_config_version": "v1",
        "seed": 1,
        "document_count": 1,
        "chunk_count": 1,
        "content_checksum": "deadbeef",
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return EvidenceCorpusManifest(**defaults)


def make_chunking_config(**overrides: Any) -> ChunkingConfig:
    defaults: dict[str, Any] = {
        "max_chars": 400,
        "min_chars": 50,
        "overlap_chars": 20,
        "version": "v1",
    }
    defaults.update(overrides)
    return ChunkingConfig(**defaults)


def make_retrieval_filter_specification(**overrides: Any) -> RetrievalFilterSpecification:
    defaults: dict[str, Any] = {}
    defaults.update(overrides)
    return RetrievalFilterSpecification(**defaults)


def make_retrieval_configuration(**overrides: Any) -> RetrievalConfiguration:
    defaults: dict[str, Any] = {
        "retrieval_configuration_id": uuid4(),
        "schema_version": "retrieval-configuration-v1",
        "retriever_name": "fixture-retriever",
        "retriever_version": "0.1.0",
        "query_construction_version": "v1",
        "top_k": 5,
        "filter_specification": make_retrieval_filter_specification(),
        "tie_break_strategy": "chunk_id_ascending",
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return RetrievalConfiguration(**defaults)


def make_retrieval_run(**overrides: Any) -> RetrievalRun:
    defaults: dict[str, Any] = {
        "retrieval_run_id": uuid4(),
        "retrieval_configuration_id": uuid4(),
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "schema_version": "retrieval-run-v1",
        "status": RetrievalRunStatus.COMPLETED,
        "query_manifest": {"scenario_id": "placeholder"},
        "warnings": [],
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return RetrievalRun(**defaults)


def make_ranked_evidence_item(**overrides: Any) -> RankedEvidenceItem:
    defaults: dict[str, Any] = {
        "evidence_chunk_id": uuid4(),
        "evidence_document_id": uuid4(),
        "rank": 0,
        "score": 0.5,
        "classification": EvidentiaryStance.NEUTRAL,
    }
    defaults.update(overrides)
    return RankedEvidenceItem(**defaults)


def make_evidence_bundle(**overrides: Any) -> EvidenceBundle:
    # NOTE: "checksum" defaults to a placeholder ("0" * 64) that will NOT
    # match a real recomputed checksum for the default (or any) items --
    # mirroring the same gotcha `content_checksum="deadbeef"` carries on
    # `make_evidence_document`/`make_evidence_chunk` above. Callers needing
    # a genuinely valid bundle must recompute the real checksum via
    # `app.adapters.postgres.retrieval_mappers.recompute_bundle_checksum`
    # and pass it explicitly as an override; construct a deliberately wrong
    # one only for checksum-mismatch-rejection tests.
    defaults: dict[str, Any] = {
        "bundle_id": uuid4(),
        "schema_version": "evidence-bundle-v1",
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "retrieval_configuration_id": uuid4(),
        "retrieval_run_id": uuid4(),
        "items": [make_ranked_evidence_item()],
        "warnings": [],
        "missing_evidence_indicators": False,
        "provenance": make_provenance(),
        "checksum": "0" * 64,
        "created_at": SAMPLE_TIME,
        "disclosure": EVIDENCE_BUNDLE_DISCLOSURE_TEXT,
    }
    defaults.update(overrides)
    return EvidenceBundle(**defaults)


def make_retrieval_ground_truth_label(**overrides: Any) -> RetrievalGroundTruthLabel:
    defaults: dict[str, Any] = {
        "label_id": uuid4(),
        "scenario_id": uuid4(),
        "evidence_chunk_id": uuid4(),
        "relevance_label": RetrievalRelevanceLabel.RELEVANT,
        "rationale": "Fixture rationale for the ground-truth label.",
        "provenance": make_provenance(),
    }
    defaults.update(overrides)
    return RetrievalGroundTruthLabel(**defaults)


def make_retrieval_evaluation_result(**overrides: Any) -> RetrievalEvaluationResult:
    defaults: dict[str, Any] = {
        "result_id": uuid4(),
        "run_id": uuid4(),
        "scenario_id": uuid4(),
        "metric_name": "mrr",
        "metric_value": 1.0,
        "undefined_reason": None,
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
        "disclosure": RETRIEVAL_EVALUATION_DISCLOSURE_TEXT,
    }
    defaults.update(overrides)
    return RetrievalEvaluationResult(**defaults)


# --- Phase 5A: claims, citations, and the human-review packet (ADR-0013, Task 5A-4B) ---


def make_analysis_claim(**overrides: Any) -> AnalysisClaim:
    defaults: dict[str, Any] = {
        "claim_id": uuid4(),
        "claim_type": ClaimType.EVIDENCE_SUPPORT,
        "claim_text": (
            "1 supporting and 0 contradicting record(s) were retrieved for this assessment."
        ),
        "support_level": EvidenceReliability.HIGH,
        "supporting_citation_ids": [uuid4()],
        "contradicting_citation_ids": [],
        "has_sufficient_support": True,
        "insufficient_support_reason": None,
        "generator_id": "deterministic-claim-generator",
        "generator_version": "claim-templates-v1",
        "provenance": make_provenance(),
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "assessment_id": None,
    }
    defaults.update(overrides)
    return AnalysisClaim(**defaults)


def make_evidence_citation(**overrides: Any) -> EvidenceCitation:
    defaults: dict[str, Any] = {
        "citation_id": uuid4(),
        "chunk_id": uuid4(),
        "document_id": uuid4(),
        "quoted_excerpt": "Fixture quoted excerpt.",
        "source_chunk_checksum": "deadbeef",
        "retrieval_score": 0.5,
        "classification": EvidentiaryStance.SUPPORTING,
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return EvidenceCitation(**defaults)


def make_claim_evidence_link(**overrides: Any) -> ClaimEvidenceLink:
    defaults: dict[str, Any] = {
        "link_id": uuid4(),
        "claim_id": uuid4(),
        "citation_id": uuid4(),
        "relationship": ClaimEvidenceRelationship.SUPPORTS,
        "link_version": "claim-evidence-link-v1",
        "provenance": make_provenance(),
        "created_at": SAMPLE_TIME,
    }
    defaults.update(overrides)
    return ClaimEvidenceLink(**defaults)


def make_human_review_packet(**overrides: Any) -> HumanReviewPacket:
    # NOTE: "checksum" defaults to a placeholder ("0" * 64) that will NOT
    # match a real recomputed checksum -- mirroring make_evidence_bundle's
    # identical documented gotcha. Callers needing a genuinely valid packet
    # must recompute the real checksum via
    # app.adapters.postgres.retrieval_mappers
    # .recompute_human_review_packet_checksum and pass it explicitly as an
    # override.
    defaults: dict[str, Any] = {
        "packet_id": uuid4(),
        "schema_version": "human-review-packet-v1",
        "dataset_snapshot_id": uuid4(),
        "scenario_id": uuid4(),
        "assessment_id": None,
        "explanation_id": uuid4(),
        "evidence_bundle_id": uuid4(),
        "explanation_kind": ExplanationKind.LOGISTIC_REGRESSION,
        "raw_probability": 0.6,
        "calibrated_probability": 0.55,
        "risk_score": None,
        "risk_tier": None,
        "threshold": 0.5,
        "should_abstain": False,
        "abstention_reason_codes": (),
        "uncertainty_lower": 0.4,
        "uncertainty_upper": 0.7,
        "supporting_evidence_count": 1,
        "contradicting_evidence_count": 0,
        "missing_evidence_indicators": False,
        "baseline_vs_trained_comparison": None,
        "model_version": "v1",
        "ruleset_version": None,
        "provenance": make_provenance(),
        "decision": None,
        "reviewer_id": None,
        "rationale": None,
        "decided_at": None,
        "created_at": SAMPLE_TIME,
        "disclosure": HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT,
        "checksum": "0" * 64,
    }
    defaults.update(overrides)
    return HumanReviewPacket(**defaults)
