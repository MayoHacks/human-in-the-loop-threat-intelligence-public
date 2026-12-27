"""Hand-pinned deterministic-rules explanation fixtures (ADR-0013, Task
5A-4A, plan section H/S's rules-family hand-pinning counterpart, added
2026-08-01).

Two hand-constructed ``Assessment`` fixtures -- needed as two separate
fixtures because ``ADVERSARIAL_AFFILIATION``/``FRIENDLY_AFFILIATION_DISCOUNT``
are mutually exclusive (``app.scoring.rules.compute_assessment``'s own
``if has_adversarial: ... elif all_friendly: ...`` structure) -- plus a
third, minimal fixture exercising every "not triggered" template at once,
and an unrecognized-factor fixture for
``app.explanation.rules_explainer.UnrecognizedRuleFactorError``. Every
``RiskFactor.description`` below is copied **verbatim** from
``backend/app/scoring/rules.py:126-182``'s own fixed description templates
-- never paraphrased -- so ``compute_rule_explanation``'s real matching
table is exercised against the exact strings the real scorer produces.

**By-hand-worked expected ``RuleExplanationComponent`` rows** (``rule_id``,
``triggered``, signed ``contribution``, ``stable_order``) are named as
module-level constants below, asserted via exact equality against
``compute_rule_explanation``'s real output in
``backend/tests/unit/explanation/test_rules_explainer_hand_pinned.py`` --
never against a second call to the same function.
"""

from uuid import UUID

from app.schemas.assessment import (
    Assessment,
    ConfidenceStatement,
    RiskFactor,
    UncertaintyStatement,
    risk_tier_for_score,
)
from app.schemas.enums import UncertaintyLevel
from app.schemas.provenance import Provenance
from app.schemas.validators import UTC_EPOCH

FIXTURE_ADVERSARIAL_ASSESSMENT_ID = UUID("c0000000-0000-4000-8000-000000000001")
FIXTURE_FRIENDLY_ASSESSMENT_ID = UUID("c0000000-0000-4000-8000-000000000002")
FIXTURE_CATEGORY_ONLY_ASSESSMENT_ID = UUID("c0000000-0000-4000-8000-000000000003")
FIXTURE_UNRECOGNIZED_ASSESSMENT_ID = UUID("c0000000-0000-4000-8000-000000000004")

FIXTURE_MODEL_VERSION = "rules-explanation-fixture-ruleset-v1"

_CORROBORATED_EVIDENCE_ID_1 = UUID("c0000000-0000-4000-8000-0000000000e1")
_CONTRADICTED_EVIDENCE_ID_1 = UUID("c0000000-0000-4000-8000-0000000000e2")
_CORROBORATED_EVIDENCE_ID_2 = UUID("c0000000-0000-4000-8000-0000000000e3")
_CONTRADICTED_EVIDENCE_ID_2 = UUID("c0000000-0000-4000-8000-0000000000e4")


def _provenance() -> Provenance:
    return Provenance(
        source_system="rules-explanation-fixture",
        source_id="fixture-1",
        retrieved_or_ingested_at=UTC_EPOCH,
    )


def _confidence() -> ConfidenceStatement:
    return ConfidenceStatement(score=0.6, basis="Fixture confidence basis.")


def _uncertainty() -> UncertaintyStatement:
    return UncertaintyStatement(
        level=UncertaintyLevel.MODERATE,
        lower_bound=0.2,
        upper_bound=0.5,
        rationale="Fixture uncertainty rationale.",
    )


def _assessment(*, assessment_id: UUID, risk_score: float, risk_factors: list[RiskFactor]) -> (
    Assessment
):
    return Assessment(
        assessment_id=assessment_id,
        subject_entity_ids=[],
        evidence_ids=[],
        risk_score=risk_score,
        risk_tier=risk_tier_for_score(risk_score),
        risk_factors=risk_factors,
        confidence=_confidence(),
        uncertainty=_uncertainty(),
        narrative="Fixture deterministic-rules assessment narrative.",
        generated_at=UTC_EPOCH,
        model_version=FIXTURE_MODEL_VERSION,
        provenance=_provenance(),
    )


# --- Fixture 1: adversarial-affiliation triggered ---

ADVERSARIAL_FIXTURE_RISK_FACTORS = [
    RiskFactor(
        description="Base severity for event category 'force_protection_anomaly'.",
        weight=0.4,
    ),
    RiskFactor(
        description=(
            "At least one subject entity has an adversarial affiliation, increasing risk."
        ),
        weight=0.15,
    ),
    RiskFactor(
        description="Corroborated evidence increases confidence in elevated risk.",
        weight=0.1,
        supporting_evidence_ids=[_CORROBORATED_EVIDENCE_ID_1],
    ),
    RiskFactor(
        description="Contradicted evidence reduces confidence in elevated risk.",
        weight=0.05,
        supporting_evidence_ids=[_CONTRADICTED_EVIDENCE_ID_1],
    ),
]

# By-hand-worked expected (rule_id, triggered, signed contribution,
# stable_order) tuples, in stable_order 0-4.
EXPECTED_ADVERSARIAL_FIXTURE_COMPONENTS = (
    ("category_base_severity", True, 0.4, 0),
    ("adversarial_affiliation", True, 0.15, 1),
    ("friendly_affiliation_discount", False, 0.0, 2),
    ("corroboration_bonus", True, 0.1, 3),
    ("contradiction_penalty", True, -0.05, 4),
)


def build_adversarial_affiliation_assessment() -> Assessment:
    return _assessment(
        assessment_id=FIXTURE_ADVERSARIAL_ASSESSMENT_ID,
        risk_score=0.6,
        risk_factors=ADVERSARIAL_FIXTURE_RISK_FACTORS,
    )


# --- Fixture 2: friendly-affiliation-discount triggered ---

FRIENDLY_FIXTURE_RISK_FACTORS = [
    RiskFactor(
        description="Base severity for event category 'contested_logistics'.",
        weight=0.3,
    ),
    RiskFactor(
        description="All subject entities have a friendly affiliation, decreasing risk.",
        weight=0.1,
    ),
    RiskFactor(
        description="Corroborated evidence increases confidence in elevated risk.",
        weight=0.2,
        supporting_evidence_ids=[_CORROBORATED_EVIDENCE_ID_2],
    ),
    RiskFactor(
        description="Contradicted evidence reduces confidence in elevated risk.",
        weight=0.05,
        supporting_evidence_ids=[_CONTRADICTED_EVIDENCE_ID_2],
    ),
]

EXPECTED_FRIENDLY_FIXTURE_COMPONENTS = (
    ("category_base_severity", True, 0.3, 0),
    ("adversarial_affiliation", False, 0.0, 1),
    ("friendly_affiliation_discount", True, -0.1, 2),
    ("corroboration_bonus", True, 0.2, 3),
    ("contradiction_penalty", True, -0.05, 4),
)


def build_friendly_affiliation_assessment() -> Assessment:
    return _assessment(
        assessment_id=FIXTURE_FRIENDLY_ASSESSMENT_ID,
        risk_score=0.35,
        risk_factors=FRIENDLY_FIXTURE_RISK_FACTORS,
    )


# --- Fixture 3: category-only (every conditional slot not-triggered) ---

CATEGORY_ONLY_FIXTURE_RISK_FACTORS = [
    RiskFactor(
        description="Base severity for event category 'escalation_risk_monitoring'.",
        weight=0.2,
    ),
]

EXPECTED_CATEGORY_ONLY_FIXTURE_COMPONENTS = (
    ("category_base_severity", True, 0.2, 0),
    ("adversarial_affiliation", False, 0.0, 1),
    ("friendly_affiliation_discount", False, 0.0, 2),
    ("corroboration_bonus", False, 0.0, 3),
    ("contradiction_penalty", False, 0.0, 4),
)


def build_category_only_assessment() -> Assessment:
    return _assessment(
        assessment_id=FIXTURE_CATEGORY_ONLY_ASSESSMENT_ID,
        risk_score=0.2,
        risk_factors=CATEGORY_ONLY_FIXTURE_RISK_FACTORS,
    )


# --- Fixture 4: an unrecognized RiskFactor.description ---

UNRECOGNIZED_FIXTURE_RISK_FACTORS = [
    RiskFactor(
        description="Base severity for event category 'contested_logistics'.",
        weight=0.3,
    ),
    RiskFactor(
        description="This factor description matches none of the five known templates.",
        weight=0.1,
    ),
]


def build_unrecognized_factor_assessment() -> Assessment:
    return _assessment(
        assessment_id=FIXTURE_UNRECOGNIZED_ASSESSMENT_ID,
        risk_score=0.4,
        risk_factors=UNRECOGNIZED_FIXTURE_RISK_FACTORS,
    )
