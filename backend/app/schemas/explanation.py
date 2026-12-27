"""Phase 5A deterministic-explanation domain contracts (ADR-0013, Task
5A-4A).

``ExplanationPacket`` is a single, unambiguous, kind-tagged aggregate root
shared by both approved explanation families (plan section H's rule-based
persistence-shape redesign, 2026-08-01): ``explanation_kind`` is an
allowlisted, exactly-one-value discriminator
(``ExplanationKind.LOGISTIC_REGRESSION`` /
``ExplanationKind.DETERMINISTIC_RULES``), never an optional pair. A
logistic-regression packet is accompanied by exactly one ordered
``FeatureContribution`` collection and zero ``RuleExplanationComponent``
rows; a deterministic-rules packet is accompanied by exactly one ordered
``RuleExplanationComponent`` collection and zero ``FeatureContribution``
rows -- enforced both here (an aggregate-invariant model_validator lives on
the pure assembler, ``app.explanation.packet``, not on this schema module
itself, since a bare ``ExplanationPacket`` instance carries no reference to
its children) and, redundantly, at the repository boundary
(``ExplanationAggregateError``, ``app.repositories.errors``).

``LogisticExplanation``/``RuleBasedExplanation`` are **pure, in-memory
computation results** returned by
``app.explanation.logistic_explainer.compute_explanation``/
``app.explanation.rules_explainer.compute_rule_explanation`` -- never
persisted directly. ``app.explanation.packet`` assembles either into the
persisted ``ExplanationPacket`` + exactly one child-record family defined
below.

Every free-text field that carries generated or reused explanation prose
(the calibration-support/abstention wording implicit in
``LogisticExplanation``'s structured fields, ``RuleExplanationComponent
.description``, ``ExplanationPacket.abstention_rationale``) is typed
``NonActionableText`` (imported from ``app.schemas.validators`` -- **not**
duplicated or relocated; see that module's docstring on the corrected
``content_safety.py``/``validators.py`` ownership split). Every float field
that carries a computed numeric value is typed ``FiniteFloat``
(``app.schemas.validators``), rejecting ``NaN``/``+inf``/``-inf`` at
construction time.

No natural-language generation anywhere in this module or its two pure
computation modules: every piece of generated text is built exclusively
from a fixed, checked-in template set with only numeric-value/feature-name/
enum substitution.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.enums import ExplanationKind, ExplanationWarning, RuleComponentKind
from app.schemas.provenance import Provenance
from app.schemas.validators import FiniteFloat, NonActionableText, UtcDatetime

# Fixed disclosure constant, mirroring EVIDENCE_BUNDLE_DISCLOSURE_TEXT's role
# (backend/app/schemas/retrieval.py) -- identical across every packet, so it
# carries no independent tamper-detection value and is outside the checksum
# envelope (see app.explanation.packet / the persistence layer's Decision 3).
EXPLANATION_DISCLOSURE_TEXT = (
    "This explanation describes a synthetic-benchmark model's or deterministic ruleset's "
    "computed output; it does not establish real-world or military predictive validity "
    "and authorizes no operational or autonomous action. See ADR-0013."
)


class LogisticFeatureContributionValue(BaseModel):
    """One feature's contribution, computed but not yet assigned a
    persisted identity (``feature_contribution_id``/``explanation_id`` are
    minted only by ``app.explanation.packet`` at assembly time). Field
    shape mirrors ``FeatureContribution`` exactly, minus its two identity
    fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_position: int = Field(ge=0)
    feature_name: str
    feature_set_version: str
    raw_value: FiniteFloat
    preprocessed_value: FiniteFloat
    coefficient: FiniteFloat
    contribution: FiniteFloat


class LogisticExplanation(BaseModel):
    """Pure, in-memory computation result of
    ``app.explanation.logistic_explainer.compute_explanation`` -- never
    persisted directly (see module docstring). Every value is copied
    verbatim from ``LogisticContributionDetail``
    (``app.training.predictor_adapter``), never recomputed differently."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # NOTE: model_id/training_run_id are deliberately NOT fields here --
    # compute_explanation is a pure function over LogisticContributionDetail
    # alone, which (like TrainedModelPredictorAdapter itself) carries no
    # model_id/training_run_id; only ModelManifestRecord (resolved by
    # TrustedArtifactLoader, one layer up) knows those. They are supplied by
    # the caller directly to app.explanation.packet.assemble_logistic_packet
    # at assembly time instead. model_version is available here (mirrors
    # LogisticContributionDetail.predictor_version, itself
    # ModelManifestRecord.algorithm_version by construction).
    model_version: str
    feature_set_version: str
    feature_contributions: tuple[LogisticFeatureContributionValue, ...]
    # Fixed-template generated prose, present only to prove the
    # schema-level NonActionableText/causal-language guard is genuinely
    # construction-time for genuinely generated text (plan section H's
    # "Causal-language enforcement" paragraph) -- not copied onto any
    # persisted row, since FeatureContribution/ExplanationPacket's own
    # authoritative field lists carry no such text field for this family.
    feature_contribution_sentences: tuple[NonActionableText, ...]
    calibration_support_note: NonActionableText | None
    intercept: FiniteFloat
    logit: FiniteFloat
    raw_probability: FiniteFloat = Field(ge=0.0, le=1.0)
    calibrated_probability: FiniteFloat = Field(ge=0.0, le=1.0)
    threshold: FiniteFloat = Field(ge=0.0, le=1.0)
    calibration_present: bool
    uncertainty_lower: FiniteFloat = Field(ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat = Field(ge=0.0, le=1.0)
    should_abstain: bool
    abstention_reason_codes: tuple[str, ...]
    abstention_rationale: NonActionableText | None
    warnings: tuple[ExplanationWarning, ...]

    @model_validator(mode="after")
    def _check_uncertainty_band_ordered(self) -> Self:
        if self.uncertainty_lower > self.uncertainty_upper:
            raise ValueError("uncertainty_lower must not exceed uncertainty_upper")
        return self

    @model_validator(mode="after")
    def _check_feature_positions_are_a_dense_ascending_range(self) -> Self:
        positions = [value.feature_position for value in self.feature_contributions]
        if positions != list(range(len(positions))):
            raise ValueError(
                "feature_contributions must be ordered by feature_position as a dense, "
                f"0-indexed, ascending range; got {positions!r}"
            )
        if len(self.feature_contribution_sentences) != len(self.feature_contributions):
            raise ValueError(
                "feature_contribution_sentences must have exactly one entry per "
                "feature_contributions entry"
            )
        return self


class RuleBasedExplanation(BaseModel):
    """Pure, in-memory computation result of
    ``app.explanation.rules_explainer.compute_rule_explanation`` -- never
    persisted directly (see module docstring). Always carries exactly five
    ``components`` -- the fixed ``RuleComponentKind`` catalog -- ordered by
    ``stable_order`` (0-4), unconditional of which subset actually
    triggered for this assessment."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    assessment_id: UUID
    ruleset_id: str
    ruleset_version: str
    components: tuple["RuleComponentValue", ...]
    uncertainty_lower: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    review_status_rationale: NonActionableText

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
    def _check_components_are_the_full_fixed_catalog(self) -> Self:
        if len(self.components) != len(RuleComponentKind):
            raise ValueError(
                f"components must carry exactly {len(RuleComponentKind)} entries (the full "
                f"fixed RuleComponentKind catalog), got {len(self.components)}"
            )
        stable_orders = [component.stable_order for component in self.components]
        if stable_orders != list(range(len(stable_orders))):
            raise ValueError(
                "components must be ordered by stable_order as a dense, 0-indexed, "
                f"ascending range; got {stable_orders!r}"
            )
        return self


class RuleComponentValue(BaseModel):
    """One rule component, computed but not yet assigned a persisted
    identity (``rule_component_id``/``explanation_id`` are minted only by
    ``app.explanation.packet`` at assembly time). Field shape mirrors
    ``RuleExplanationComponent`` exactly, minus its two identity fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: RuleComponentKind
    rule_version: str
    stable_order: int = Field(ge=0)
    triggered: bool
    contribution: FiniteFloat
    supporting_evidence_ids: tuple[UUID, ...]
    description: NonActionableText
    warning: str | None = None


RuleBasedExplanation.model_rebuild()


class ExplanationPacket(BaseModel):
    """The persisted aggregate root shared by both approved explanation
    families (plan section H's rule-based persistence-shape redesign). See
    module docstring for the exactly-one-child-family invariant and where
    it is enforced."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    explanation_id: UUID
    schema_version: str
    explanation_kind: ExplanationKind
    explanation_generator_id: str
    explanation_generator_version: str
    # NOTE (deviation, resolves a real grounding gap -- verified directly
    # against the committed Assessment schema, backend/app/schemas/
    # assessment.py): the plan's section H names dataset_snapshot_id/
    # scenario_id as "common metadata carried regardless of kind," but the
    # real, committed Assessment record (Phase 2) has no dataset_snapshot_id/
    # scenario_id field at all -- deterministic-rules assessments are scored
    # from raw ObservedEvent/EvidenceItem/SyntheticEntity records, entirely
    # independent of Phase 4A's dataset-snapshot/scenario benchmark
    # abstraction. Both fields are therefore Optional here: always populated
    # for LOGISTIC_REGRESSION (from the real, already-verified dataset
    # snapshot/scenario an inference call resolved), correctly None for
    # DETERMINISTIC_RULES (there is no dataset-snapshot/scenario concept for
    # a Phase 2 Assessment to supply -- this is the correct representation,
    # not an omission, mirroring the same "Phase 2 has no X concept"
    # reasoning already applied to should_abstain/abstention_* below).
    dataset_snapshot_id: UUID | None = None
    scenario_id: UUID | None = None
    assessment_id: UUID | None = None
    model_id: UUID | None = None
    model_version: str | None = None
    training_run_id: UUID | None = None
    ruleset_id: str | None = None
    ruleset_version: str | None = None
    retrieval_run_id: UUID | None = None
    evidence_bundle_id: UUID | None = None
    raw_probability: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    calibrated_probability: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    threshold: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    calibration_present: bool | None = None
    uncertainty_lower: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    uncertainty_upper: FiniteFloat | None = Field(default=None, ge=0.0, le=1.0)
    should_abstain: bool
    abstention_reason_codes: tuple[str, ...] = Field(default_factory=tuple)
    abstention_rationale: NonActionableText | None = None
    warnings: tuple[ExplanationWarning, ...] = Field(default_factory=tuple)
    is_synthetic: Literal[True] = True
    provenance: Provenance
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
    def _check_dataset_snapshot_and_scenario_populated_for_logistic(self) -> Self:
        if self.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION and (
            self.dataset_snapshot_id is None or self.scenario_id is None
        ):
            raise ValueError(
                "explanation_kind=LOGISTIC_REGRESSION requires dataset_snapshot_id and "
                "scenario_id to both be populated"
            )
        return self

    @model_validator(mode="after")
    def _check_assessment_or_model_pairing_invariant(self) -> Self:
        """Enforces that ``explanation_kind = LOGISTIC_REGRESSION`` implies
        ``model_id``/``model_version``/``training_run_id`` are all
        populated and ``assessment_id``/``ruleset_id``/``ruleset_version``
        are all ``None``, and symmetrically for ``DETERMINISTIC_RULES``
        (plan section H, added 2026-08-01). This is the earlier of two
        enforcement layers (domain-construction time); the persistence
        layer's ``CHECK`` constraint on ``explanation_runs`` is
        defense-in-depth against a hypothetical direct-SQL bypass, not the
        primary enforcement layer.
        """
        model_fields_populated = (
            self.model_id is not None
            and self.model_version is not None
            and self.training_run_id is not None
        )
        rules_fields_populated = (
            self.assessment_id is not None
            and self.ruleset_id is not None
            and self.ruleset_version is not None
        )
        model_fields_absent = (
            self.model_id is None and self.model_version is None and self.training_run_id is None
        )
        rules_fields_absent = (
            self.assessment_id is None and self.ruleset_id is None and self.ruleset_version is None
        )
        if self.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
            if not (model_fields_populated and rules_fields_absent):
                raise ValueError(
                    "explanation_kind=LOGISTIC_REGRESSION requires model_id/model_version/"
                    "training_run_id to all be populated and assessment_id/ruleset_id/"
                    "ruleset_version to all be None"
                )
        else:
            if not (rules_fields_populated and model_fields_absent):
                raise ValueError(
                    "explanation_kind=DETERMINISTIC_RULES requires assessment_id/ruleset_id/"
                    "ruleset_version to all be populated and model_id/model_version/"
                    "training_run_id to all be None"
                )
        return self

    @model_validator(mode="after")
    def _check_probability_fields_match_kind(self) -> Self:
        """Restates section H's field-population rule for the probability/
        calibration/threshold field group as a construction-time guard: all
        four populated for LOGISTIC_REGRESSION, all four None for
        DETERMINISTIC_RULES (the rules path has no trained model and no
        calibration)."""
        probability_fields = (
            self.raw_probability,
            self.calibrated_probability,
            self.threshold,
            self.calibration_present,
        )
        if self.explanation_kind == ExplanationKind.LOGISTIC_REGRESSION:
            if any(field is None for field in probability_fields):
                raise ValueError(
                    "explanation_kind=LOGISTIC_REGRESSION requires raw_probability/"
                    "calibrated_probability/threshold/calibration_present to all be populated"
                )
        else:
            if any(field is not None for field in probability_fields):
                raise ValueError(
                    "explanation_kind=DETERMINISTIC_RULES requires raw_probability/"
                    "calibrated_probability/threshold/calibration_present to all be None"
                )
        return self

    @model_validator(mode="after")
    def _check_deterministic_rules_never_abstains(self) -> Self:
        """Phase 2 deterministic scoring has no abstention concept -- this
        is not an omission, it is the correct representation of "this
        explanation family cannot abstain" (plan section H)."""
        is_rules_kind = self.explanation_kind == ExplanationKind.DETERMINISTIC_RULES
        is_invalid_rules_abstention = is_rules_kind and (
            self.should_abstain is not False
            or self.abstention_reason_codes
            or self.abstention_rationale is not None
        )
        if is_invalid_rules_abstention:
            raise ValueError(
                "explanation_kind=DETERMINISTIC_RULES requires should_abstain=False, "
                "abstention_reason_codes=(), abstention_rationale=None"
            )
        return self


class FeatureContribution(BaseModel):
    """A persisted, logistic-only, ordered child record -- addressable
    only through its owning packet's ``explanation_id`` (plan section
    H/L)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_contribution_id: UUID
    explanation_id: UUID
    feature_position: int = Field(ge=0)
    feature_name: str
    feature_set_version: str
    raw_value: FiniteFloat
    preprocessed_value: FiniteFloat
    coefficient: FiniteFloat
    contribution: FiniteFloat


class RuleExplanationComponent(BaseModel):
    """A persisted, deterministic-rules-only, ordered child record --
    addressable only through its owning packet's ``explanation_id`` (plan
    section H/L)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_component_id: UUID
    explanation_id: UUID
    rule_id: RuleComponentKind
    rule_version: str
    stable_order: int = Field(ge=0)
    triggered: bool
    contribution: FiniteFloat
    supporting_evidence_ids: tuple[UUID, ...] = Field(default_factory=tuple)
    description: NonActionableText
    warning: str | None = None
