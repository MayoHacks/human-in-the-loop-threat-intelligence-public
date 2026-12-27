"""Phase 5A claim/citation/human-review-packet domain contracts (ADR-0013,
Task 5A-4B).

``AnalysisClaim``/``EvidenceCitation``/``ClaimEvidenceLink`` are deterministic,
rule-based, append-only records: a claim's ``claim_text`` is generated
exclusively via ``app.claims.templates``'s fixed, versioned templates with
only numeric/enum/id substitution -- never an LLM, never free-form caller
narrative. Citations resolve grounding (``chunk_id``/``quoted_excerpt``/
``source_chunk_checksum``) against an already-loaded ``EvidenceChunk`` at
*build* time (``app.claims.citation``, called from ``app.services.claims``)
-- this module carries no chunk-content field itself, so it cannot validate
the substring relationship on its own; that is the pure construction
function's job.

``HumanReviewPacket`` is a **read-only composition/view artifact** with
respect to Phase 2's review workflow (``app.review.workflow``): it never
calls ``submit_review()`` and never constructs a ``HumanReview`` itself.
Per plan section J's 2026-08-03 architecture-reviewer correction (section
AE), it carries ``explanation_id``/``evidence_bundle_id`` as plain UUID
references -- never the full nested ``ExplanationPacket``/``EvidenceBundle``
object -- and does **not** carry ``claims``/``citations``/``links`` as
schema fields: those are sibling child records, returned together with the
packet as a ``(packet, claims, citations, links)`` tuple by
``HumanReviewPacketRepository.get``/``.get_for_assessment``, exactly
mirroring ``ExplanationRepository``'s ``(packet, feature_contributions,
rule_components)`` return shape.

``created_at``/``disclosure`` are outside every checksum envelope in this
module, matching Decisions 1/3's identical exclusions. Only
``HumanReviewPacket`` carries a checksum (Decision 4, point 1) --
``AnalysisClaim``/``EvidenceCitation``/``ClaimEvidenceLink`` carry no
independent checksum field of their own; the one exception,
``EvidenceCitation.source_chunk_checksum``, is not a self-checksum but a
copied reference value used for the separate citation-vs-live-chunk
integrity check (section I/S), unrelated to the aggregate-checksum design.

Evaluation-truth isolation: nothing in this module imports
``app.schemas.retrieval_evaluation`` or carries a
``RetrievalGroundTruthLabel`` field -- see
``backend/tests/unit/schemas/test_claims_schema.py``'s layer-4/5
field-name-absence test (``app.schemas.metadata_visibility
.assert_no_evaluation_only_fields``).
"""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import (
    ClaimEvidenceRelationship,
    ClaimType,
    EvidenceReliability,
    EvidentiaryStance,
    ExplanationKind,
    ReviewStatus,
    RiskTier,
)
from app.schemas.provenance import Provenance
from app.schemas.validators import (
    FiniteFloat,
    NonActionableText,
    SafeText,
    UtcDatetime,
    reject_real_data_indicators,
)

# AnalysisClaim.claim_text's composed type (plan section I, 2026-08-03
# security-governance-reviewer correction, section AE): NonActionableText's
# operational-language check PLUS SafeText's real-data-indicator check,
# mirroring EvidenceDocumentContent's identical composition
# (app.schemas.evidence_corpus) -- colocated here since it is claim-specific,
# not shared by any other schema module.
AnalysisClaimText = Annotated[NonActionableText, AfterValidator(reject_real_data_indicators)]

# Fixed disclosure constant, mirroring EXPLANATION_DISCLOSURE_TEXT/
# EVIDENCE_BUNDLE_DISCLOSURE_TEXT's identical role: identical across every
# packet, so it carries no independent tamper-detection value and is
# explicitly outside the checksum envelope (Decision 4, point 3).
HUMAN_REVIEW_PACKET_DISCLOSURE_TEXT = (
    "This human-review packet composes synthetic-benchmark retrieval, explanation, and "
    "claim/citation output for analyst review; it does not establish real-world or military "
    "predictive validity, is not itself a review decision, and authorizes no operational or "
    "autonomous action. See ADR-0013."
)


class AnalysisClaim(BaseModel):
    """One deterministic, rule-based, human-readable claim about an
    assessment/explanation, generated exclusively via
    ``app.claims.templates``'s fixed templates (plan section I)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: UUID
    claim_type: ClaimType
    claim_text: AnalysisClaimText
    support_level: EvidenceReliability
    supporting_citation_ids: list[UUID] = Field(default_factory=list)
    contradicting_citation_ids: list[UUID] = Field(default_factory=list)
    has_sufficient_support: bool
    insufficient_support_reason: str | None = None
    generator_id: str
    generator_version: str
    provenance: Provenance
    # Added 2026-08-03 per architecture-reviewer's Task 5A-4B gate-resolution
    # re-review (plan section AE): required so the cross-snapshot citation
    # check (section I's "Enforced rules") has something on the claim side
    # to compare a resolved chunk's dataset_snapshot_id against. Resolved
    # from the same already-verified EvidenceBundle/ExplanationPacket
    # linkage the claim is built from -- never independently re-derived.
    dataset_snapshot_id: UUID
    scenario_id: UUID
    assessment_id: UUID | None = None
    is_synthetic: Literal[True] = True

    @model_validator(mode="after")
    def _check_insufficient_support_reason_required_iff_insufficient(self) -> Self:
        if self.has_sufficient_support and self.insufficient_support_reason is not None:
            raise ValueError(
                "insufficient_support_reason must be omitted when has_sufficient_support is True"
            )
        if not self.has_sufficient_support and self.insufficient_support_reason is None:
            raise ValueError(
                "insufficient_support_reason is required when has_sufficient_support is False"
            )
        return self

    @model_validator(mode="after")
    def _check_support_matches_citation_presence(self) -> Self:
        """Every claim either has >=1 supporting citation, or
        has_sufficient_support is False (plan section I's "Enforced
        rules")."""
        if not self.supporting_citation_ids and self.has_sufficient_support:
            raise ValueError(
                "has_sufficient_support cannot be True with zero supporting_citation_ids"
            )
        return self


class EvidenceCitation(BaseModel):
    """One citation of a specific ``EvidenceChunk`` in support of, or in
    contradiction to, an ``AnalysisClaim`` -- resolved and grounded at
    claim-build time (``app.services.claims``), never re-resolved at read
    time (plan section I: no delete operation exists anywhere in the
    evidence corpus, so citation resolution can only fail at build time)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: UUID
    chunk_id: UUID
    document_id: UUID
    quoted_excerpt: SafeText
    source_chunk_checksum: str
    retrieval_score: float
    classification: EvidentiaryStance
    # Added (resolves security-governance-reviewer blocking finding SEC-B3,
    # section Y/AE): every other persisted record in this plan carries
    # is_synthetic/provenance; citations are persisted, append-only rows,
    # not ephemeral computed values, so they are in scope for that rule too.
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime


class ClaimEvidenceLink(BaseModel):
    """Links one ``AnalysisClaim`` to one ``EvidenceCitation`` with an
    explicit ``SUPPORTS``/``CONTRADICTS`` relationship (plan section I)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    link_id: UUID
    claim_id: UUID
    citation_id: UUID
    relationship: ClaimEvidenceRelationship
    link_version: str
    # Same SEC-B3 rationale as EvidenceCitation above.
    is_synthetic: Literal[True] = True
    provenance: Provenance
    created_at: UtcDatetime


class HumanReviewPacket(BaseModel):
    """A read-only composition/view artifact over an already-built
    ``ExplanationPacket``/``EvidenceBundle``/claim set, for human-analyst
    review (plan section J).

    ``claims``/``citations``/``links`` are deliberately **not** fields on
    this schema (2026-08-03 architecture-reviewer correction, section AE) --
    see module docstring.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    packet_id: UUID
    schema_version: str
    # Denormalized scenario-summary fields, mirroring how
    # RetrievalRun.query_manifest denormalizes a flat summary rather than
    # embedding a full object. Nullable for the identical reason
    # ExplanationPacket.dataset_snapshot_id/scenario_id are nullable: a
    # Phase 2 Assessment (DETERMINISTIC_RULES path) carries no
    # dataset-snapshot/scenario concept at all.
    dataset_snapshot_id: UUID | None = None
    scenario_id: UUID | None = None
    assessment_id: UUID | None = None
    explanation_id: UUID
    evidence_bundle_id: UUID
    explanation_kind: ExplanationKind
    # Prediction/probability (trained-model path) or risk_score/risk_tier
    # (deterministic path) -- populated per explanation_kind, symmetric with
    # ExplanationPacket's own kind-conditional field-population rule.
    raw_probability: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    calibrated_probability: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    risk_score: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    risk_tier: RiskTier | None = None
    threshold: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    should_abstain: bool
    abstention_reason_codes: tuple[str, ...] = Field(default_factory=tuple)
    uncertainty_lower: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    # Derived supporting/contradicting evidence-count summaries and
    # missing-evidence warning (plan section J).
    supporting_evidence_count: int = Field(ge=0)
    contradicting_evidence_count: int = Field(ge=0)
    missing_evidence_indicators: bool
    # Deterministic-baseline-vs-trained-model comparison block, present only
    # when both were computed. Today this is always None: ExplanationPacket
    # is a single-kind aggregate root by construction (Task 5A-4A), so no
    # single BuildHumanReviewPacket call ever has both a deterministic and a
    # trained-model explanation to compare for the same subject -- this is a
    # faithful representation of that invariant, not a shortcut.
    baseline_vs_trained_comparison: dict[str, float] | None = None
    model_version: str | None = None
    ruleset_version: str | None = None
    is_synthetic: Literal[True] = True
    provenance: Provenance
    # human_decision fields -- all nullable, populated from the existing
    # Phase 2 HumanReview (if any) at build time (plan section J's
    # "Connection to existing Phase 2 workflow" note). Never set by this
    # packet itself.
    decision: ReviewStatus | None = None
    reviewer_id: str | None = None
    rationale: SafeText | None = None
    decided_at: UtcDatetime | None = None
    created_at: UtcDatetime
    disclosure: str = Field(min_length=1)
    checksum: str

    @model_validator(mode="after")
    def _check_uncertainty_band_ordered(self) -> Self:
        if (
            self.uncertainty_lower is not None
            and self.uncertainty_upper is not None
            and self.uncertainty_lower > self.uncertainty_upper
        ):
            raise ValueError("uncertainty_lower must not exceed uncertainty_upper")
        return self

    @model_validator(mode="after")
    def _check_prediction_fields_match_explanation_kind(self) -> Self:
        if self.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
            if (
                self.raw_probability is None
                or self.calibrated_probability is None
                or self.model_version is None
            ):
                raise ValueError(
                    "explanation_kind=LOGISTIC_REGRESSION requires raw_probability/"
                    "calibrated_probability/model_version to all be populated"
                )
            if self.risk_score is not None or self.risk_tier is not None:
                raise ValueError(
                    "explanation_kind=LOGISTIC_REGRESSION requires risk_score/risk_tier "
                    "to both be None"
                )
        else:
            if self.risk_score is None or self.risk_tier is None:
                raise ValueError(
                    "explanation_kind=DETERMINISTIC_RULES requires risk_score/risk_tier to "
                    "both be populated"
                )
            if self.raw_probability is not None or self.calibrated_probability is not None:
                raise ValueError(
                    "explanation_kind=DETERMINISTIC_RULES requires raw_probability/"
                    "calibrated_probability to both be None"
                )
        return self

    @model_validator(mode="after")
    def _check_human_decision_fields_consistent(self) -> Self:
        fields = (self.decision, self.reviewer_id, self.rationale, self.decided_at)
        all_present = all(field is not None for field in fields)
        all_absent = all(field is None for field in fields)
        if not (all_present or all_absent):
            raise ValueError(
                "decision/reviewer_id/rationale/decided_at must be all populated or all None"
            )
        return self
