"""Deterministic, fixed claim-text templates (ADR-0013, Task 5A-4B, plan
section I's "Generation" paragraph).

Every function here builds a plain ``str`` from a fixed template with only
numeric/enum/id substitution -- never an LLM, never free-form caller
narrative. The returned string is validated against
``app.schemas.claims.AnalysisClaimText`` only when an ``AnalysisClaim`` is
actually constructed from it (this module has no dependency on that schema
module, keeping it a plain string-formatting utility); every template below
is hand-reviewed to already satisfy that type's operational-language/
real-data-indicator checks.

Pure, no-I/O: imports nothing from ``app.repositories``/``app.services``
(verified by ``backend/tests/unit/claims/test_architecture_boundary.py``).
"""

CLAIM_TEMPLATE_SET_VERSION = "claim-templates-v1"
CLAIM_GENERATOR_ID = "deterministic-claim-generator"


def risk_summary_logistic_text(
    *, calibrated_probability: float, threshold: float, should_abstain: bool
) -> str:
    abstention_clause = (
        "the model abstained from a decision at this threshold"
        if should_abstain
        else "the model did not abstain at this threshold"
    )
    return (
        f"The trained model's calibrated probability for this assessment is "
        f"{calibrated_probability:.4f} against a decision threshold of {threshold:.4f}; "
        f"{abstention_clause}."
    )


def risk_summary_rules_text(*, risk_score: float, risk_tier: str) -> str:
    return (
        f"The deterministic rules-based risk score for this assessment is "
        f"{risk_score:.4f}, corresponding to risk tier {risk_tier}."
    )


def evidence_support_text(*, supporting_count: int, contradicting_count: int) -> str:
    return (
        f"{supporting_count} supporting and {contradicting_count} contradicting record(s) "
        "were retrieved for this assessment."
    )


def evidence_contradiction_text(*, contradicting_count: int) -> str:
    return (
        f"{contradicting_count} retrieved record(s) carry a contradicting evidentiary stance "
        "relative to this assessment and are preserved for review."
    )


def uncertainty_note_text(*, lower: float, upper: float) -> str:
    return f"This assessment's stated uncertainty band spans {lower:.4f} to {upper:.4f}."


def abstention_note_text() -> str:
    return "This assessment's underlying explanation carries an abstention result for review."


def insufficient_evidence_text() -> str:
    return "No supporting evidentiary record was retrieved for this assessment."
