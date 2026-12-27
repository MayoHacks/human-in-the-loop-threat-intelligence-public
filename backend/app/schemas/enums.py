from enum import StrEnum


class ProvenanceOrigin(StrEnum):
    SYNTHETIC_GENERATOR = "synthetic_generator"
    INGESTED_SOURCE = "ingested_source"


class EntityType(StrEnum):
    PERSON = "person"
    ORGANIZATION = "organization"
    MILITARY_STYLE_UNIT = "military_style_unit"
    INSTALLATION = "installation"
    TASK_FORCE = "task_force"
    INFRASTRUCTURE_ASSET = "infrastructure_asset"
    DIGITAL_ASSET = "digital_asset"
    LOGISTICS_NODE = "logistics_node"
    OPERATIONAL_AREA = "operational_area"


class AffiliationStance(StrEnum):
    FRIENDLY = "friendly"
    ADVERSARIAL = "adversarial"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


class EventCategory(StrEnum):
    FORCE_PROTECTION_ANOMALY = "force_protection_anomaly"
    CONTESTED_LOGISTICS = "contested_logistics"
    COMMUNICATIONS_DEGRADATION = "communications_degradation"
    CYBER_ENABLED_OPERATIONAL_DISRUPTION = "cyber_enabled_operational_disruption"
    SUSPICIOUS_MOVEMENT_OR_POSTURE_CHANGE = "suspicious_movement_or_posture_change"
    INFRASTRUCTURE_INTERRUPTION = "infrastructure_interruption"
    COORDINATED_MULTI_DOMAIN_INDICATORS = "coordinated_multi_domain_indicators"
    DECEPTION_OR_CONFLICTING_EVIDENCE = "deception_or_conflicting_evidence"
    ESCALATION_RISK_MONITORING = "escalation_risk_monitoring"
    INCOMPLETE_INFORMATION_ASSESSMENT = "incomplete_information_assessment"


class SourceFormat(StrEnum):
    STRUCTURED = "structured"
    SEMI_STRUCTURED = "semi_structured"
    UNSTRUCTURED = "unstructured"


class EvidenceType(StrEnum):
    DIRECT_OBSERVATION = "direct_observation"
    DOCUMENTARY = "documentary"
    TESTIMONIAL = "testimonial"
    SENSOR = "sensor"
    DERIVED_ANALYTIC = "derived_analytic"


class EvidenceReliability(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNKNOWN = "unknown"


class CorroborationStatus(StrEnum):
    UNCORROBORATED = "uncorroborated"
    PARTIALLY_CORROBORATED = "partially_corroborated"
    CORROBORATED = "corroborated"
    CONTRADICTED = "contradicted"


class SignalLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class UncertaintyLevel(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class RiskTier(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    MODIFIED = "modified"
    REJECTED = "rejected"
    ESCALATED = "escalated"


class AuditAction(StrEnum):
    # CREATED covers domain-lifecycle creation (e.g. an Assessment); GENERATED
    # is specifically the synthetic-data generator producing a whole Scenario
    # bundle -- the two are deliberately distinct concepts.
    CREATED = "created"
    GENERATED = "generated"
    VALIDATED = "validated"
    VALIDATION_FAILED = "validation_failed"
    SCORED = "scored"
    REVIEWED = "reviewed"
    SUBMITTED_FOR_REVIEW = "submitted_for_review"
    REVIEW_STARTED = "review_started"
    APPROVED = "approved"
    MODIFIED = "modified"
    ESCALATED = "escalated"
    REJECTED = "rejected"
    # Phase 4A benchmark-run audit action (ADR-0011).
    BENCHMARK_RUN_RECORDED = "benchmark_run_recorded"
    # Phase 5A evidence-corpus registration audit action (ADR-0013, Task 5A-2A).
    EVIDENCE_CORPUS_REGISTERED = "evidence_corpus_registered"
    # Phase 5A retrieval-run/evidence-bundle audit actions (ADR-0013, Task
    # 5A-3), emitted only by CreateEvidenceBundleForScenario -- never by the
    # non-persisting RetrieveEvidenceForScenario query operation.
    RETRIEVAL_RUN_EXECUTED = "retrieval_run_executed"
    EVIDENCE_BUNDLE_CREATED = "evidence_bundle_created"
    # Phase 5A explanation-construction audit action (ADR-0013, Task 5A-4A),
    # emitted by both ExplainTrustedPrediction (logistic-regression path) and
    # ExplainDeterministicAssessment (deterministic-rules path) -- one shared
    # action, disambiguated by the AuditEvent's own explanation_kind detail.
    EXPLANATION_GENERATED = "explanation_generated"
    # Phase 5A claim/citation/human-review-packet audit action (ADR-0013,
    # Task 5A-4B), emitted by BuildHumanReviewPacket only.
    HUMAN_REVIEW_PACKET_BUILT = "human_review_packet_built"
    # Phase 5A retrieval-evaluation-benchmark audit action (ADR-0013, Task
    # 5A-5), emitted by RunRetrievalBenchmark only -- GetRetrievalEvaluationResult
    # is a read and appends no audit event.
    RETRIEVAL_BENCHMARK_RUN = "retrieval_benchmark_run"
    # Phase 6 analyst-generation-attempt/verification audit actions (ADR-0014
    # D12, Task 6E), emitted by GenerateAnalystNarrative only -- every attempt
    # (succeeded or failed) and every verification (any overall_status) is
    # audited with no exception; the read-only Get*/List* services append no
    # audit event.
    ANALYST_GENERATION_ATTEMPT_SUCCEEDED = "analyst_generation_attempt_succeeded"
    ANALYST_GENERATION_ATTEMPT_FAILED = "analyst_generation_attempt_failed"
    ANALYST_VERIFICATION_RECORDED = "analyst_verification_recorded"
    # Phase 14 (task C5): a human-authorized model lifecycle transition
    # (candidate, approval, rejection, retirement), emitted by MarkModelCandidate,
    # RequestModelApproval, RejectModel, and RetireModel only. The per-model
    # history in model_lifecycle_events is unchanged.
    MODEL_LIFECYCLE_TRANSITIONED = "model_lifecycle_transitioned"


# --- Phase 5A: evidence-corpus / retrieval foundation (ADR-0013) ---
# These enums back backend/app/schemas/evidence_corpus.py and
# backend/app/schemas/retrieval_evaluation.py. Task 5A-1 defines the
# schemas; the Retriever/lexical-ranking/explanation/claims code that
# would consume these enums is out of scope for this task (see ADR-0013).


class EvidenceDocumentType(StrEnum):
    OBSERVATION_REPORT = "observation_report"
    STRUCTURED_EVENT_SUMMARY = "structured_event_summary"
    SENSOR_SOURCE_SUMMARY = "sensor_source_summary"
    HISTORICAL_SCENARIO_NOTE = "historical_scenario_note"
    CONTEXTUAL_NOTE = "contextual_note"


class FictionalSourceCategory(StrEnum):
    """A small, curated set of fictional-only evidence-source labels,
    consistent with the fictional theme in
    ``synthetic_data/generators/name_pools.py`` (ADR-0006)."""

    FIELD_SENSOR_NETWORK = "field_sensor_network"
    LIAISON_REPORTING = "liaison_reporting"
    OPEN_SOURCE_MONITORING = "open_source_monitoring"
    INTERNAL_LOGISTICS_LOG = "internal_logistics_log"
    THIRD_PARTY_ANALYST_NOTE = "third_party_analyst_note"


class EvidentiaryStance(StrEnum):
    """An *authored* corpus property set at generation time -- never the
    retrieval-evaluation relevance truth (``RetrievalRelevanceLabel``,
    ``RetrievalGroundTruthLabel``)."""

    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    NEUTRAL = "neutral"
    AMBIGUOUS = "ambiguous"


class MetadataVisibility(StrEnum):
    """Classification of who/what may see a given field (ADR-0013).
    See ``app.schemas.metadata_visibility`` for the field-name registry."""

    RETRIEVABLE = "retrievable"
    FILTERABLE = "filterable"
    EVALUATION_ONLY = "evaluation_only"
    ADMINISTRATIVE = "administrative"
    NEVER_EXPOSED_HTTP = "never_exposed_http"


class RetrievalRelevanceLabel(StrEnum):
    """Evaluation-only relevance truth for one evidence chunk. Read only
    by a future retrieval-evaluation benchmark -- never by the retriever,
    query builder, or any retrieval/bundle/claim-construction code."""

    RELEVANT = "relevant"
    CONTRADICTING = "contradicting"
    IRRELEVANT = "irrelevant"


class RetrievalWarning(StrEnum):
    """Structured retrieval-run/bundle warning codes (ADR-0013, plan
    section K), never free-text warning strings.
    See ``app.schemas.retrieval.RetrievalRun``/``EvidenceBundle``."""

    EMPTY_QUERY = "empty_query"
    NO_MATCHING_EVIDENCE = "no_matching_evidence"
    LOW_CONFIDENCE_MATCH = "low_confidence_match"


class RetrievalRunStatus(StrEnum):
    """A ``RetrievalRun``'s lifecycle status. Task 5A-2B never executes
    retrieval -- it only ever receives and persists a complete,
    already-finished run aggregate, so ``COMPLETED`` is the only reachable
    value in this task's scope. Modeled as a typed ``StrEnum`` rather than
    a bare string constant, per this project's convention for new Phase 5A
    status fields."""

    COMPLETED = "completed"


# --- Phase 5A: deterministic explanation construction (ADR-0013, Task 5A-4A) ---


class ExplanationKind(StrEnum):
    """``ExplanationPacket``'s discriminator -- an allowlisted, exactly-
    one-value field, not an optional pair (plan section H's rule-based
    persistence-shape redesign)."""

    LOGISTIC_REGRESSION = "logistic_regression"
    DETERMINISTIC_RULES = "deterministic_rules"


class RuleComponentKind(StrEnum):
    """The fixed five-slot catalog grounded in ``app.scoring.rules``'s
    real, fixed, comment-documented risk-factor generation order ("fixed
    order: category, affiliation, corroboration, contradiction",
    ``backend/app/scoring/rules.py:126-182``). See
    ``app.explanation.rules_explainer`` for the matching table and sign
    convention."""

    CATEGORY_BASE_SEVERITY = "category_base_severity"
    ADVERSARIAL_AFFILIATION = "adversarial_affiliation"
    FRIENDLY_AFFILIATION_DISCOUNT = "friendly_affiliation_discount"
    CORROBORATION_BONUS = "corroboration_bonus"
    CONTRADICTION_PENALTY = "contradiction_penalty"


class ExplanationWarning(StrEnum):
    """Structured explanation-packet warning codes (plan section H),
    never free-text warning strings. A small, structured starting set;
    extending it later is additive."""

    LOW_CALIBRATION_SUPPORT = "low_calibration_support"
    MODEL_ABSTAINED = "model_abstained"


# --- Phase 5A: claims, citations, and the human-review packet (ADR-0013, Task 5A-4B) ---


class ClaimType(StrEnum):
    """``AnalysisClaim.claim_type``'s allowlisted, exactly-one-value
    discriminator (plan section I) -- never a free-form or caller-supplied
    claim type. Claim text is generated exclusively via
    ``app.claims.templates``'s fixed, versioned templates."""

    RISK_SUMMARY = "risk_summary"
    FEATURE_CONTRIBUTION = "feature_contribution"
    EVIDENCE_SUPPORT = "evidence_support"
    EVIDENCE_CONTRADICTION = "evidence_contradiction"
    UNCERTAINTY_NOTE = "uncertainty_note"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class ClaimEvidenceRelationship(StrEnum):
    """``ClaimEvidenceLink.relationship``'s allowlisted values (plan section
    I) -- exactly ``SUPPORTS``/``CONTRADICTS``, never a third "context-only"
    or "insufficient" relation kind."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
