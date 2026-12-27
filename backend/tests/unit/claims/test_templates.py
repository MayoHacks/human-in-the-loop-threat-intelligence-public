"""Unit tests for ``app.claims.templates`` (ADR-0013, Task 5A-4B): every
template is a deterministic, fixed-string function with only numeric/enum
substitution -- byte-identical output for identical input across repeated
calls, and every produced string passes ``AnalysisClaimText``'s validation
when actually used to construct an ``AnalysisClaim`` (proven indirectly via
``tests/unit/claims/test_review_packet.py``; here we hand-pin the exact
expected string for each template, independently of the template function
itself, per this project's "expected values must be independently pinned"
convention).
"""

from app.claims import templates


def test_risk_summary_logistic_text_is_deterministic_and_hand_pinned() -> None:
    text = templates.risk_summary_logistic_text(
        calibrated_probability=0.6789, threshold=0.5, should_abstain=False
    )
    expected = (
        "The trained model's calibrated probability for this assessment is 0.6789 against a "
        "decision threshold of 0.5000; the model did not abstain at this threshold."
    )
    assert text == expected
    assert templates.risk_summary_logistic_text(
        calibrated_probability=0.6789, threshold=0.5, should_abstain=False
    ) == text


def test_risk_summary_logistic_text_reflects_abstention() -> None:
    text = templates.risk_summary_logistic_text(
        calibrated_probability=0.5, threshold=0.5, should_abstain=True
    )
    assert "the model abstained from a decision at this threshold" in text


def test_risk_summary_rules_text_is_deterministic_and_hand_pinned() -> None:
    text = templates.risk_summary_rules_text(risk_score=0.4321, risk_tier="moderate")
    expected = (
        "The deterministic rules-based risk score for this assessment is 0.4321, corresponding "
        "to risk tier moderate."
    )
    assert text == expected


def test_evidence_support_text_is_deterministic_and_hand_pinned() -> None:
    text = templates.evidence_support_text(supporting_count=3, contradicting_count=1)
    assert text == (
        "3 supporting and 1 contradicting record(s) were retrieved for this assessment."
    )


def test_evidence_contradiction_text_is_deterministic_and_hand_pinned() -> None:
    text = templates.evidence_contradiction_text(contradicting_count=2)
    assert text == (
        "2 retrieved record(s) carry a contradicting evidentiary stance relative to this "
        "assessment and are preserved for review."
    )


def test_uncertainty_note_text_is_deterministic_and_hand_pinned() -> None:
    text = templates.uncertainty_note_text(lower=0.1, upper=0.9)
    assert text == "This assessment's stated uncertainty band spans 0.1000 to 0.9000."


def test_insufficient_evidence_text_is_deterministic_and_hand_pinned() -> None:
    assert (
        templates.insufficient_evidence_text()
        == "No supporting evidentiary record was retrieved for this assessment."
    )


def test_no_template_contains_a_banned_operational_phrase() -> None:
    from app.schemas.content_safety import BANNED_OPERATIONAL_SUBSTRINGS

    samples = [
        templates.risk_summary_logistic_text(
            calibrated_probability=0.5, threshold=0.5, should_abstain=False
        ),
        templates.risk_summary_rules_text(risk_score=0.5, risk_tier="moderate"),
        templates.evidence_support_text(supporting_count=1, contradicting_count=1),
        templates.evidence_contradiction_text(contradicting_count=1),
        templates.uncertainty_note_text(lower=0.1, upper=0.9),
        templates.abstention_note_text(),
        templates.insufficient_evidence_text(),
    ]
    for sample in samples:
        lowered = sample.lower()
        for banned in BANNED_OPERATIONAL_SUBSTRINGS:
            assert banned not in lowered, f"{sample!r} contains banned phrase {banned!r}"
