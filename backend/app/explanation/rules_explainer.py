"""Pure, no-I/O deterministic-rules explanation computation (ADR-0013, Task
5A-4A, plan section H's "Rule-component identity"/"Rule-based persistence
shape" design).

``compute_rule_explanation(assessment: Assessment) -> RuleBasedExplanation``
reports which of the five fixed ``RuleComponentKind`` slots fired for an
already-scored ``Assessment`` (``Assessment.risk_factors``, already on the
frozen Phase 2 record), their weights and ``supporting_evidence_ids``,
``assessment.model_version`` (the ruleset version), and
``assessment.confidence``/``assessment.uncertainty``, and restates
``assessment.review_status`` as a human-review requirement. Pure
composition over an already-loaded ``Assessment`` argument -- no I/O, no
rescoring, no redesign of ``app.scoring.rules``'s own scoring/rule-
evaluation logic.

**Grounding (verified directly against ``backend/app/scoring/rules.py:
126-182``):** the deterministic scoring function builds ``risk_factors`` in
a fixed, hand-authored, comment-documented order ("fixed order: category,
affiliation, corroboration, contradiction"), from exactly five possible
slots, each gated by a fixed condition and each using a fixed description
template. ``_MATCHING_TABLE`` below mirrors that exact structure -- each
kind's exact description-template prefix/exact string, its fixed catalog
position, and whether it is additive or subtractive to the raw score
(mirroring ``rules.py``'s own ``raw +=``/``raw -=`` structure).

**Fail-closed matching, stated explicitly:** if a ``RiskFactor.description``
matches none of the five known templates, ``UnrecognizedRuleFactorError`` is
raised -- the factor is never silently omitted from the explanation and no
placeholder ``RuleComponentKind`` is ever invented. This design is coupled
to ``rules.py``'s current hand-authored description wording; a future
ruleset edit that changes that wording without updating this matching table
in lockstep must fail closed here, not silently degrade.
"""

from app.schemas.assessment import Assessment, RiskFactor
from app.schemas.enums import RuleComponentKind
from app.schemas.explanation import RuleBasedExplanation, RuleComponentValue

RULESET_ID = "deterministic-rules-baseline"

_CATEGORY_PREFIX = "Base severity for event category"
_ADVERSARIAL_TEXT = (
    "At least one subject entity has an adversarial affiliation, increasing risk."
)
_FRIENDLY_TEXT = "All subject entities have a friendly affiliation, decreasing risk."
_CORROBORATION_TEXT = "Corroborated evidence increases confidence in elevated risk."
_CONTRADICTION_TEXT = "Contradicted evidence reduces confidence in elevated risk."

# Fixed catalog position (stable_order) and additive(+)/subtractive(-) sign,
# mirroring rules.py's own raw +=/raw -= structure exactly. Order here is
# also the fixed, checked-in stable_order every RuleBasedExplanation.components
# tuple is emitted in, unconditional of which subset of rules triggered.
_CATALOG: tuple[tuple[RuleComponentKind, int, int], ...] = (
    (RuleComponentKind.CATEGORY_BASE_SEVERITY, 0, 1),
    (RuleComponentKind.ADVERSARIAL_AFFILIATION, 1, 1),
    (RuleComponentKind.FRIENDLY_AFFILIATION_DISCOUNT, 2, -1),
    (RuleComponentKind.CORROBORATION_BONUS, 3, 1),
    (RuleComponentKind.CONTRADICTION_PENALTY, 4, -1),
)

_NOT_TRIGGERED_TEMPLATES: dict[RuleComponentKind, str] = {
    RuleComponentKind.CATEGORY_BASE_SEVERITY: (
        "No category base severity factor was present in this assessment; this factor did "
        "not contribute to the assessed risk score."
    ),
    RuleComponentKind.ADVERSARIAL_AFFILIATION: (
        "No subject entity has an adversarial affiliation; this factor did not contribute "
        "to the assessed risk score."
    ),
    RuleComponentKind.FRIENDLY_AFFILIATION_DISCOUNT: (
        "Not all subject entities have a friendly affiliation; this factor did not "
        "contribute to the assessed risk score."
    ),
    RuleComponentKind.CORROBORATION_BONUS: (
        "No corroborated-evidence contribution was computed for this assessment; this "
        "factor did not contribute to the assessed risk score."
    ),
    RuleComponentKind.CONTRADICTION_PENALTY: (
        "No contradicted-evidence penalty was computed for this assessment; this factor "
        "did not contribute to the assessed risk score."
    ),
}


class UnrecognizedRuleFactorError(Exception):
    """Raised when a ``RiskFactor.description`` matches none of the five
    known ``RuleComponentKind`` templates (mirrors
    ``IncompatibleFeatureSchemaError``'s fail-closed, no-degraded-object
    contract) -- the factor is never silently omitted and no placeholder
    kind is ever invented."""


def _match_kind(description: str) -> RuleComponentKind:
    if description.startswith(_CATEGORY_PREFIX):
        return RuleComponentKind.CATEGORY_BASE_SEVERITY
    if description == _ADVERSARIAL_TEXT:
        return RuleComponentKind.ADVERSARIAL_AFFILIATION
    if description == _FRIENDLY_TEXT:
        return RuleComponentKind.FRIENDLY_AFFILIATION_DISCOUNT
    if description == _CORROBORATION_TEXT:
        return RuleComponentKind.CORROBORATION_BONUS
    if description == _CONTRADICTION_TEXT:
        return RuleComponentKind.CONTRADICTION_PENALTY
    raise UnrecognizedRuleFactorError(
        f"RiskFactor.description {description!r} matches none of the five known "
        "RuleComponentKind templates"
    )


def _match_risk_factors(risk_factors: list[RiskFactor]) -> dict[RuleComponentKind, RiskFactor]:
    matched: dict[RuleComponentKind, RiskFactor] = {}
    for factor in risk_factors:
        kind = _match_kind(factor.description)
        matched[kind] = factor
    return matched


def _review_status_rationale(assessment: Assessment) -> str:
    return (
        f"This assessment has review_status={assessment.review_status.value!r} and requires "
        "human review before any action is taken; a deterministic-rules explanation never "
        "auto-transitions review status."
    )


def compute_rule_explanation(assessment: Assessment) -> RuleBasedExplanation:
    """Pure function over an already-loaded ``Assessment`` -- see module
    docstring. Always emits all five ``RuleComponentKind`` slots, ordered by
    the fixed catalog ``stable_order`` (0-4), unconditional of which subset
    triggered for this assessment."""
    matched_by_kind = _match_risk_factors(list(assessment.risk_factors))

    components: list[RuleComponentValue] = []
    for kind, stable_order, sign in _CATALOG:
        factor = matched_by_kind.get(kind)
        triggered = factor is not None
        contribution = float(sign) * factor.weight if factor is not None else 0.0
        supporting_evidence_ids = tuple(factor.supporting_evidence_ids) if factor else ()
        description = factor.description if factor is not None else _NOT_TRIGGERED_TEMPLATES[kind]
        components.append(
            RuleComponentValue(
                rule_id=kind,
                rule_version=assessment.model_version,
                stable_order=stable_order,
                triggered=triggered,
                contribution=contribution,
                supporting_evidence_ids=supporting_evidence_ids,
                description=description,
                warning=None,
            )
        )

    return RuleBasedExplanation(
        assessment_id=assessment.assessment_id,
        ruleset_id=RULESET_ID,
        ruleset_version=assessment.model_version,
        components=tuple(components),
        uncertainty_lower=assessment.uncertainty.lower_bound,
        uncertainty_upper=assessment.uncertainty.upper_bound,
        review_status_rationale=_review_status_rationale(assessment),
    )
