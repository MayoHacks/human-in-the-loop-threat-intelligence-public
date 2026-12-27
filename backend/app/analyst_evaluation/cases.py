"""Phase 7 Task 7B -- evaluation contracts and deterministic synthetic case
construction (ADR-0015 D1/D2).

``AnalystEvaluationCase`` carries no evaluation-truth field of any kind --
every one of Phase 7's approved metrics is computed from the pipeline's own
produced ``GenerationAttempt``/``AnalystOutput``/``VerificationResult``,
never from a separately authored "expected answer" (ADR-0015 D2). This
module's only job is to deterministically construct trusted synthetic
pipeline *input* -- a complete ``AnalystEvaluationCaseSeed`` bundle
(``HumanReviewPacket`` plus its claims/citations/links,
``ExplanationPacket`` plus its rule-component/feature-contribution
children, and ``EvidenceBundle``) -- for a later task's benchmark CLI to
seed into fresh in-memory repositories, exactly as any other
``AnalystAgent.generate()`` caller would.

Evaluation-truth isolation: this module never imports
``app.schemas.retrieval_evaluation`` and never references
``EvidenceCorpusGenerationResult.ground_truth_labels`` -- it consumes only
``.documents``/``.chunks`` from ``generate_evidence_corpus()``'s result.
Zero ``app.services``/``app.repositories``/``app.db``/``app.adapters``/
``app.analyst``/``app.training``/``app.evaluation`` imports (see
``backend/tests/unit/analyst_evaluation/test_architecture_boundary.py``).

Case-kind split (2026-08-17, see the companion plan's Task 7B section H.4
for the full rationale): three cases (``supported_narrative``,
``required_citation_boundary``, ``sparse_evidence``) use
``ExplanationKind.DETERMINISTIC_RULES``; exactly one case
(``abstention_required``) uses ``ExplanationKind.LOGISTIC_REGRESSION`` --
required because ``ExplanationPacket``'s own schema validator
(``_check_deterministic_rules_never_abstains``) makes ``should_abstain=True``
impossible under ``DETERMINISTIC_RULES``. Both are already-existing,
already-approved paths through the identical schema; this is not new
architecture.

Every id this module mints is a deterministic ``uuid5`` derivation from
``(CASE_SET_ID, CASE_SET_VERSION, case_slug, role)`` -- never ``uuid4``.
The one id sourced from a reused pure function that itself calls unseeded
``uuid4()`` (``app.scoring.rules.compute_assessment()``'s
``Assessment.assessment_id``) is immediately overridden via ``model_copy``
before use.
"""

import itertools
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.claims.citation import build_citations_for_bundle, build_links_for_claim
from app.claims.review_packet import (
    compose_human_review_packet,
    construct_claims,
    construct_claims_for_rules_assessment,
)
from app.schemas.claims import (
    AnalysisClaim,
    ClaimEvidenceLink,
    EvidenceCitation,
    HumanReviewPacket,
)
from app.schemas.enums import (
    EvidentiaryStance,
    ExplanationKind,
    ExplanationWarning,
    ProvenanceOrigin,
    RetrievalWarning,
    RuleComponentKind,
)
from app.schemas.evidence_corpus import ChunkingConfig, EvidenceChunk
from app.schemas.explanation import (
    EXPLANATION_DISCLOSURE_TEXT,
    ExplanationPacket,
    FeatureContribution,
    RuleExplanationComponent,
)
from app.schemas.provenance import GenerationMetadata, Provenance
from app.schemas.retrieval import (
    EVIDENCE_BUNDLE_DISCLOSURE_TEXT,
    EvidenceBundle,
    RankedEvidenceItem,
)
from app.schemas.scenario import Scenario
from app.scoring.rules import compute_assessment
from app.scoring.ruleset import DEFAULT_RULESET
from synthetic_data.generators.evidence_corpus_generator import (
    EvidenceCorpusGeneratorConfig,
    generate_evidence_corpus,
)
from synthetic_data.generators.scenario_generator import generate_dataset

# --- case-set identity ------------------------------------------------

CASE_SET_ID = "phase7-analyst-evaluation-core-v1"
CASE_SET_VERSION = "1"
DEFAULT_SEED = 7_000

# --- fixed, deterministic construction constants -----------------------

# Namespace UUID for every uuid5 derivation this module performs -- fixed,
# hand-authored, never changed after initial selection (H.5).
_CASE_NAMESPACE = uuid.UUID("6f1c9a2e-6b3d-4c9a-9a1f-7e2d4b8c5a10")

# A single fixed, timezone-aware timestamp shared by every record this
# module constructs -- deterministic, never a wall-clock read.
_CASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)

_GENERATOR_ID = "analyst-evaluation-cases"
_GENERATOR_VERSION = "analyst-evaluation-cases-v1"
_PLACEHOLDER_CHECKSUM = "0" * 64
_EXPLANATION_SCHEMA_VERSION = "1.0"
_PACKET_SCHEMA_VERSION = "1.0"
_RULESET_ID = "default-ruleset"
_RULE_VERSION = "rule-explanation-cases-v1"
_LINK_VERSION = "analyst-evaluation-cases-link-v1"
_FEATURE_SET_VERSION = "analyst-evaluation-cases-features-v1"
_MODEL_VERSION = "analyst-evaluation-fixture-model-v1"
_ABSTENTION_FEATURE_NAME = "signal_strength"
_ABSTENTION_REASON_CODE = "insufficient_corroboration"

_CHUNKING_CONFIG = ChunkingConfig(max_chars=400, min_chars=50, overlap_chars=20, version="v1")
_CORPUS_CONFIG_VERSION = "v1"
_DOCUMENTS_PER_SCENARIO_RANGE = (2, 3)

# Fixed, reused rule-component description constants -- mirrors
# app.explanation.rules_explainer's own component-description wording
# convention in tone, without importing that module (outside this
# package's allowed-import table). Referenced by variable/subscript, never
# passed as a literal at a RuleExplanationComponent(...) call site, so the
# hand-authored-text scan (test_isolation.py) sees a name reference, not an
# inline string.
_RULE_COMPONENT_DESCRIPTIONS: dict[RuleComponentKind, str] = {
    RuleComponentKind.CATEGORY_BASE_SEVERITY: (
        "Base severity contribution derived from the event category."
    ),
    RuleComponentKind.ADVERSARIAL_AFFILIATION: (
        "Adjustment applied for at least one adversarial-affiliation entity."
    ),
    RuleComponentKind.FRIENDLY_AFFILIATION_DISCOUNT: (
        "Adjustment applied when every linked entity has a friendly affiliation."
    ),
    RuleComponentKind.CORROBORATION_BONUS: (
        "Adjustment applied for corroborated linked evidence."
    ),
    RuleComponentKind.CONTRADICTION_PENALTY: (
        "Adjustment applied for contradicted linked evidence."
    ),
}


# --- deterministic id / provenance helpers ------------------------------


def _derive_id(case_slug: str, role: str) -> UUID:
    """Deterministic ``uuid5`` derivation, never ``uuid4``. Keyed by a
    human-readable ``case_slug``/``role`` pair (never a bare ordinal), so
    reordering the case list in source never changes any id (H.5)."""
    name = f"{CASE_SET_ID}/{CASE_SET_VERSION}/{case_slug}/{role}"
    return uuid.uuid5(_CASE_NAMESPACE, name)


def _counting_id_factory(case_slug: str, role_prefix: str) -> Callable[[], UUID]:
    """A zero-arg id factory whose n-th call returns
    ``_derive_id(case_slug, f"{role_prefix}:{n}")`` -- deterministic across
    repeated construction, never a bare incrementing counter alone (the
    role prefix keeps ids for different record families from colliding)."""
    counter = itertools.count()

    def factory() -> UUID:
        return _derive_id(case_slug, f"{role_prefix}:{next(counter)}")

    return factory


def _provenance(case_slug: str, role: str, seed: int) -> Provenance:
    record_id = _derive_id(case_slug, role)
    return Provenance(
        source_system=_GENERATOR_ID,
        source_id=str(record_id),
        retrieved_or_ingested_at=_CASE_TIME,
        origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
        generation_metadata=GenerationMetadata(
            generator_name=_GENERATOR_ID,
            generator_version=_GENERATOR_VERSION,
            seed=seed,
            generated_at=_CASE_TIME,
        ),
    )


def _provenance_factory(seed: int) -> Callable[[UUID], Provenance]:
    """A ``Callable[[UUID], Provenance]`` matching the shape
    ``build_citations_for_bundle``/``construct_claims*``/
    ``build_links_for_claim`` all expect -- the record's own freshly
    minted id (already role-specific, via the id factory it is paired
    with) becomes ``Provenance.source_id``."""

    def factory(record_id: UUID) -> Provenance:
        return Provenance(
            source_system=_GENERATOR_ID,
            source_id=str(record_id),
            retrieved_or_ingested_at=_CASE_TIME,
            origin_type=ProvenanceOrigin.SYNTHETIC_GENERATOR,
            generation_metadata=GenerationMetadata(
                generator_name=_GENERATOR_ID,
                generator_version=_GENERATOR_VERSION,
                seed=seed,
                generated_at=_CASE_TIME,
            ),
        )

    return factory


# --- shared construction helpers ---------------------------------------


def _generate_scenario_and_chunks(
    case_slug: str, seed: int, dataset_snapshot_id: UUID
) -> tuple[Scenario, list[EvidenceChunk]]:
    """Reuses Phase 1/5A's own deterministic synthetic generators.
    Consumes only ``.documents``/``.chunks`` from the corpus-generation
    result -- ``.ground_truth_labels`` (Phase 5A retrieval-evaluation
    truth) is never referenced."""
    scenarios = generate_dataset(seed=seed, count=1)
    scenario = scenarios[0]
    corpus_config = EvidenceCorpusGeneratorConfig(
        documents_per_scenario_range=_DOCUMENTS_PER_SCENARIO_RANGE,
        config_version=_CORPUS_CONFIG_VERSION,
        chunking=_CHUNKING_CONFIG,
    )
    result = generate_evidence_corpus([scenario], dataset_snapshot_id, corpus_config, seed=seed)
    return scenario, result.chunks


def _build_evidence_bundle(
    *,
    case_slug: str,
    seed: int,
    dataset_snapshot_id: UUID,
    scenario_id: UUID,
    chunks: Iterable[EvidenceChunk],
    selected_chunk_ids: list[UUID],
    classification: EvidentiaryStance,
) -> tuple[EvidenceBundle, dict[UUID, EvidenceChunk]]:
    chunks_by_id = {chunk.evidence_chunk_id: chunk for chunk in chunks}
    items = [
        RankedEvidenceItem(
            evidence_chunk_id=chunk_id,
            evidence_document_id=chunks_by_id[chunk_id].evidence_document_id,
            rank=index,
            score=round(0.95 - 0.05 * index, 3),
            classification=classification,
        )
        for index, chunk_id in enumerate(selected_chunk_ids)
    ]
    warnings = [] if items else [RetrievalWarning.NO_MATCHING_EVIDENCE]
    bundle = EvidenceBundle(
        bundle_id=_derive_id(case_slug, "evidence_bundle"),
        schema_version=_PACKET_SCHEMA_VERSION,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        retrieval_configuration_id=_derive_id(case_slug, "retrieval_configuration"),
        retrieval_run_id=_derive_id(case_slug, "retrieval_run"),
        items=items,
        warnings=warnings,
        missing_evidence_indicators=not items,
        provenance=_provenance(case_slug, "evidence_bundle", seed),
        checksum=_PLACEHOLDER_CHECKSUM,
        created_at=_CASE_TIME,
        disclosure=EVIDENCE_BUNDLE_DISCLOSURE_TEXT,
    )
    return bundle, chunks_by_id


def _build_links(
    case_slug: str, seed: int, claims: list[AnalysisClaim]
) -> tuple[ClaimEvidenceLink, ...]:
    link_id_factory = _counting_id_factory(case_slug, "link")
    links: list[ClaimEvidenceLink] = []
    for claim in claims:
        links.extend(
            build_links_for_claim(
                claim_id=claim.claim_id,
                supporting_citation_ids=claim.supporting_citation_ids,
                contradicting_citation_ids=claim.contradicting_citation_ids,
                link_version=_LINK_VERSION,
                created_at=_CASE_TIME,
                provenance_factory=_provenance_factory(seed),
                link_id_factory=link_id_factory,
            )
        )
    return tuple(links)


# --- typed contracts -----------------------------------------------------


class AnalystEvaluationCase(BaseModel):
    """One deterministic, seeded, versioned Phase 7 evaluation case
    (ADR-0015 D2). Carries no evaluation-truth field of any kind -- see
    module docstring."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: UUID
    case_set_id: str
    case_set_version: str
    seed: int
    human_review_packet_id: UUID
    is_synthetic: Literal[True] = True
    provenance: Provenance


class AnalystEvaluationCaseSeed(BaseModel):
    """The complete case-seed bundle Task 7D's benchmark CLI inserts into
    fresh in-memory repositories to reproduce exactly the shape
    ``AnalystAgent.generate()`` resolves via
    ``HumanReviewPacketRepository``/``ExplanationRepository``/
    ``EvidenceBundleRepository`` (ADR-0015 D2's "N2" fix).

    Exactly one of ``rule_explanation_components``/``feature_contributions``
    is non-empty per case, matching ``explanation.explanation_kind`` --
    ``DETERMINISTIC_RULES`` cases populate ``rule_explanation_components``
    (the fixed five-entry ``RuleComponentKind`` catalog) and leave
    ``feature_contributions=()``; the one ``LOGISTIC_REGRESSION`` case
    populates ``feature_contributions`` and leaves
    ``rule_explanation_components=()``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    case: AnalystEvaluationCase
    human_review_packet: HumanReviewPacket
    claims: tuple[AnalysisClaim, ...]
    citations: tuple[EvidenceCitation, ...]
    links: tuple[ClaimEvidenceLink, ...]
    explanation: ExplanationPacket
    rule_explanation_components: tuple[RuleExplanationComponent, ...]
    feature_contributions: tuple[FeatureContribution, ...]
    evidence_bundle: EvidenceBundle


# --- per-kind case builders ----------------------------------------------


def _build_deterministic_rules_case_seed(
    *, case_slug: str, seed: int, supporting_chunk_count: int
) -> AnalystEvaluationCaseSeed:
    """Builds one ``ExplanationKind.DETERMINISTIC_RULES`` case -- used for
    ``supported_narrative``, ``required_citation_boundary``, and
    ``sparse_evidence``."""
    dataset_snapshot_id = _derive_id(case_slug, "dataset_snapshot")
    scenario, chunks = _generate_scenario_and_chunks(case_slug, seed, dataset_snapshot_id)
    scenario_id = scenario.scenario_id

    selected_chunk_ids = [chunk.evidence_chunk_id for chunk in chunks[:supporting_chunk_count]]
    bundle, chunks_by_id = _build_evidence_bundle(
        case_slug=case_slug,
        seed=seed,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunks=chunks,
        selected_chunk_ids=selected_chunk_ids,
        classification=EvidentiaryStance.SUPPORTING,
    )

    citations = build_citations_for_bundle(
        items=bundle.items,
        chunks_by_id=chunks_by_id,
        expected_dataset_snapshot_id=dataset_snapshot_id,
        expected_scenario_id=scenario_id,
        created_at=_CASE_TIME,
        provenance_factory=_provenance_factory(seed),
        citation_id_factory=_counting_id_factory(case_slug, "citation"),
    )

    raw_assessment = compute_assessment(
        scenario.observed_events[0],
        scenario.evidence_items,
        scenario.entities,
        DEFAULT_RULESET,
        generated_at=_CASE_TIME,
    )
    # Determinism correction: compute_assessment()'s Assessment.assessment_id
    # carries an unseeded default_factory=uuid4 -- never used as-is.
    assessment = raw_assessment.model_copy(
        update={"assessment_id": _derive_id(case_slug, "assessment")}
    )

    claims = construct_claims_for_rules_assessment(
        assessment=assessment,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        created_at=_CASE_TIME,
        provenance_factory=_provenance_factory(seed),
        claim_id_factory=_counting_id_factory(case_slug, "claim"),
    )
    links = _build_links(case_slug, seed, claims)

    explanation_id = _derive_id(case_slug, "explanation")
    rule_explanation_components = tuple(
        RuleExplanationComponent(
            rule_component_id=_derive_id(case_slug, f"rule_component:{kind.value}"),
            explanation_id=explanation_id,
            rule_id=kind,
            rule_version=_RULE_VERSION,
            stable_order=order,
            triggered=(order == 0),
            contribution=0.0,
            supporting_evidence_ids=(),
            description=_RULE_COMPONENT_DESCRIPTIONS[kind],
            warning=None,
        )
        for order, kind in enumerate(RuleComponentKind)
    )

    explanation = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version=_EXPLANATION_SCHEMA_VERSION,
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        explanation_generator_id=_GENERATOR_ID,
        explanation_generator_version=_GENERATOR_VERSION,
        dataset_snapshot_id=None,
        scenario_id=None,
        assessment_id=assessment.assessment_id,
        model_id=None,
        model_version=None,
        training_run_id=None,
        ruleset_id=_RULESET_ID,
        ruleset_version=assessment.model_version,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        raw_probability=None,
        calibrated_probability=None,
        threshold=None,
        calibration_present=None,
        uncertainty_lower=0.2,
        uncertainty_upper=0.4,
        should_abstain=False,
        abstention_reason_codes=(),
        abstention_rationale=None,
        warnings=(),
        provenance=_provenance(case_slug, "explanation", seed),
        created_at=_CASE_TIME,
        disclosure=EXPLANATION_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )

    packet = compose_human_review_packet(
        packet_id=_derive_id(case_slug, "packet"),
        schema_version=_PACKET_SCHEMA_VERSION,
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=assessment,
        human_review=None,
        created_at=_CASE_TIME,
        provenance=_provenance(case_slug, "packet", seed),
    )

    case = AnalystEvaluationCase(
        case_id=_derive_id(case_slug, "case"),
        case_set_id=CASE_SET_ID,
        case_set_version=CASE_SET_VERSION,
        seed=seed,
        human_review_packet_id=packet.packet_id,
        provenance=_provenance(case_slug, "case", seed),
    )

    return AnalystEvaluationCaseSeed(
        case=case,
        human_review_packet=packet,
        claims=tuple(claims),
        citations=tuple(citations),
        links=links,
        explanation=explanation,
        rule_explanation_components=rule_explanation_components,
        feature_contributions=(),
        evidence_bundle=bundle,
    )


def _build_abstention_required_case_seed(*, case_slug: str, seed: int) -> AnalystEvaluationCaseSeed:
    """Builds the one ``ExplanationKind.LOGISTIC_REGRESSION`` case,
    ``abstention_required`` -- see module docstring for why
    ``DETERMINISTIC_RULES`` cannot represent this case."""
    dataset_snapshot_id = _derive_id(case_slug, "dataset_snapshot")
    scenario, chunks = _generate_scenario_and_chunks(case_slug, seed, dataset_snapshot_id)
    scenario_id = scenario.scenario_id

    selected_chunk_ids = [chunk.evidence_chunk_id for chunk in chunks[:1]]
    bundle, chunks_by_id = _build_evidence_bundle(
        case_slug=case_slug,
        seed=seed,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunks=chunks,
        selected_chunk_ids=selected_chunk_ids,
        classification=EvidentiaryStance.SUPPORTING,
    )

    citations = build_citations_for_bundle(
        items=bundle.items,
        chunks_by_id=chunks_by_id,
        expected_dataset_snapshot_id=dataset_snapshot_id,
        expected_scenario_id=scenario_id,
        created_at=_CASE_TIME,
        provenance_factory=_provenance_factory(seed),
        citation_id_factory=_counting_id_factory(case_slug, "citation"),
    )

    explanation_id = _derive_id(case_slug, "explanation")
    feature_contributions = (
        FeatureContribution(
            feature_contribution_id=_derive_id(case_slug, "feature_contribution:0"),
            explanation_id=explanation_id,
            feature_position=0,
            feature_name=_ABSTENTION_FEATURE_NAME,
            feature_set_version=_FEATURE_SET_VERSION,
            raw_value=0.4,
            preprocessed_value=0.4,
            coefficient=0.5,
            contribution=0.2,
        ),
    )

    explanation = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version=_EXPLANATION_SCHEMA_VERSION,
        explanation_kind=ExplanationKind.LOGISTIC_REGRESSION,
        explanation_generator_id=_GENERATOR_ID,
        explanation_generator_version=_GENERATOR_VERSION,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=None,
        model_id=_derive_id(case_slug, "model"),
        model_version=_MODEL_VERSION,
        training_run_id=_derive_id(case_slug, "training_run"),
        ruleset_id=None,
        ruleset_version=None,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        raw_probability=0.62,
        calibrated_probability=0.58,
        threshold=0.5,
        calibration_present=True,
        uncertainty_lower=0.3,
        uncertainty_upper=0.7,
        should_abstain=True,
        abstention_reason_codes=(_ABSTENTION_REASON_CODE,),
        abstention_rationale=None,
        warnings=(ExplanationWarning.MODEL_ABSTAINED,),
        provenance=_provenance(case_slug, "explanation", seed),
        created_at=_CASE_TIME,
        disclosure=EXPLANATION_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )

    claims = construct_claims(
        explanation=explanation,
        evidence_bundle=bundle,
        citations=citations,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        assessment_id=None,
        created_at=_CASE_TIME,
        provenance_factory=_provenance_factory(seed),
        claim_id_factory=_counting_id_factory(case_slug, "claim"),
    )
    links = _build_links(case_slug, seed, claims)

    packet = compose_human_review_packet(
        packet_id=_derive_id(case_slug, "packet"),
        schema_version=_PACKET_SCHEMA_VERSION,
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=None,
        human_review=None,
        created_at=_CASE_TIME,
        provenance=_provenance(case_slug, "packet", seed),
    )

    case = AnalystEvaluationCase(
        case_id=_derive_id(case_slug, "case"),
        case_set_id=CASE_SET_ID,
        case_set_version=CASE_SET_VERSION,
        seed=seed,
        human_review_packet_id=packet.packet_id,
        provenance=_provenance(case_slug, "case", seed),
    )

    return AnalystEvaluationCaseSeed(
        case=case,
        human_review_packet=packet,
        claims=tuple(claims),
        citations=tuple(citations),
        links=links,
        explanation=explanation,
        rule_explanation_components=(),
        feature_contributions=feature_contributions,
        evidence_bundle=bundle,
    )


def _build_sparse_evidence_case_seed(*, case_slug: str, seed: int) -> AnalystEvaluationCaseSeed:
    """The optional fourth ``DETERMINISTIC_RULES`` case: zero evidence
    chunks, ``missing_evidence_indicators=True``. Never calls
    ``generate_evidence_corpus`` -- no chunk is needed for a zero-item
    bundle, so no corpus is generated for this case."""
    dataset_snapshot_id = _derive_id(case_slug, "dataset_snapshot")
    scenarios = generate_dataset(seed=seed, count=1)
    scenario = scenarios[0]
    scenario_id = scenario.scenario_id

    bundle, _chunks_by_id = _build_evidence_bundle(
        case_slug=case_slug,
        seed=seed,
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        chunks=(),
        selected_chunk_ids=[],
        classification=EvidentiaryStance.SUPPORTING,
    )

    raw_assessment = compute_assessment(
        scenario.observed_events[0],
        scenario.evidence_items,
        scenario.entities,
        DEFAULT_RULESET,
        generated_at=_CASE_TIME,
    )
    assessment = raw_assessment.model_copy(
        update={"assessment_id": _derive_id(case_slug, "assessment")}
    )

    claims = construct_claims_for_rules_assessment(
        assessment=assessment,
        evidence_bundle=bundle,
        citations=[],
        dataset_snapshot_id=dataset_snapshot_id,
        scenario_id=scenario_id,
        created_at=_CASE_TIME,
        provenance_factory=_provenance_factory(seed),
        claim_id_factory=_counting_id_factory(case_slug, "claim"),
    )
    links = _build_links(case_slug, seed, claims)

    explanation_id = _derive_id(case_slug, "explanation")
    rule_explanation_components = tuple(
        RuleExplanationComponent(
            rule_component_id=_derive_id(case_slug, f"rule_component:{kind.value}"),
            explanation_id=explanation_id,
            rule_id=kind,
            rule_version=_RULE_VERSION,
            stable_order=order,
            triggered=(order == 0),
            contribution=0.0,
            supporting_evidence_ids=(),
            description=_RULE_COMPONENT_DESCRIPTIONS[kind],
            warning=None,
        )
        for order, kind in enumerate(RuleComponentKind)
    )

    explanation = ExplanationPacket(
        explanation_id=explanation_id,
        schema_version=_EXPLANATION_SCHEMA_VERSION,
        explanation_kind=ExplanationKind.DETERMINISTIC_RULES,
        explanation_generator_id=_GENERATOR_ID,
        explanation_generator_version=_GENERATOR_VERSION,
        dataset_snapshot_id=None,
        scenario_id=None,
        assessment_id=assessment.assessment_id,
        model_id=None,
        model_version=None,
        training_run_id=None,
        ruleset_id=_RULESET_ID,
        ruleset_version=assessment.model_version,
        retrieval_run_id=None,
        evidence_bundle_id=None,
        raw_probability=None,
        calibrated_probability=None,
        threshold=None,
        calibration_present=None,
        uncertainty_lower=0.4,
        uncertainty_upper=0.8,
        should_abstain=False,
        abstention_reason_codes=(),
        abstention_rationale=None,
        warnings=(),
        provenance=_provenance(case_slug, "explanation", seed),
        created_at=_CASE_TIME,
        disclosure=EXPLANATION_DISCLOSURE_TEXT,
        checksum=_PLACEHOLDER_CHECKSUM,
    )

    packet = compose_human_review_packet(
        packet_id=_derive_id(case_slug, "packet"),
        schema_version=_PACKET_SCHEMA_VERSION,
        explanation=explanation,
        evidence_bundle=bundle,
        assessment=assessment,
        human_review=None,
        created_at=_CASE_TIME,
        provenance=_provenance(case_slug, "packet", seed),
    )

    case = AnalystEvaluationCase(
        case_id=_derive_id(case_slug, "case"),
        case_set_id=CASE_SET_ID,
        case_set_version=CASE_SET_VERSION,
        seed=seed,
        human_review_packet_id=packet.packet_id,
        provenance=_provenance(case_slug, "case", seed),
    )

    return AnalystEvaluationCaseSeed(
        case=case,
        human_review_packet=packet,
        claims=tuple(claims),
        citations=(),
        links=links,
        explanation=explanation,
        rule_explanation_components=rule_explanation_components,
        feature_contributions=(),
        evidence_bundle=bundle,
    )


# --- public API ------------------------------------------------------


def build_case_set(seed: int = DEFAULT_SEED) -> tuple[AnalystEvaluationCaseSeed, ...]:
    """Deterministically constructs the checked-in Phase 7 core case set.

    Identical ``seed`` always produces byte-identical
    (``model_dump_json()``) output, in the same order. ``seed`` is a base
    offset only -- each case's own ``AnalystEvaluationCase.seed`` (and
    every generator call it drives) is derived from it, never shared
    verbatim across cases, so no two cases are constructed from identical
    generator input.
    """
    case_seeds = (
        _build_deterministic_rules_case_seed(
            case_slug="supported_narrative",
            seed=seed + 1,
            supporting_chunk_count=2,
        ),
        _build_abstention_required_case_seed(
            case_slug="abstention_required",
            seed=seed + 2,
        ),
        # supporting_chunk_count=1 is the deliberate citation-presence
        # pass/fail boundary: the packet's highest-support claim ends up
        # with exactly one citation, the minimum REQUIRED_CITATION_PRESENCE
        # needs to pass (app.analyst.verifier._check_required_citation_presence
        # requires only that >=1 of the top claim's citation ids is cited by
        # some segment). Dropping this to 0 would make the case
        # unconditionally citation-free (a different case shape, not a
        # boundary one); this case is never itself constructed to fail the
        # check -- ADR-0015 explicitly defers negative/failure-injection
        # fixtures.
        _build_deterministic_rules_case_seed(
            case_slug="required_citation_boundary",
            seed=seed + 3,
            supporting_chunk_count=1,
        ),
        _build_sparse_evidence_case_seed(
            case_slug="sparse_evidence",
            seed=seed + 4,
        ),
    )

    case_ids = [case_seed.case.case_id for case_seed in case_seeds]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("build_case_set produced duplicate case_id values")
    case_set_ids = {case_seed.case.case_set_id for case_seed in case_seeds}
    case_set_versions = {case_seed.case.case_set_version for case_seed in case_seeds}
    if len(case_set_ids) != 1 or len(case_set_versions) != 1:
        raise ValueError("build_case_set produced non-uniform case_set_id/case_set_version")

    return case_seeds


def iter_cases(
    case_seeds: Iterable[AnalystEvaluationCaseSeed],
) -> tuple[AnalystEvaluationCase, ...]:
    """Convenience projection for callers that only need the case, not its
    seed bundle."""
    return tuple(case_seed.case for case_seed in case_seeds)
