import inspect

import pytest

from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition, SeverityClass
from app.labeling.labels import compute_label
from app.labeling.registry import UnknownLabelDefinitionVersionError, resolve_label_definition
from app.schemas.assessment import risk_tier_for_score
from app.schemas.enums import SignalLevel
from tests.unit.labeling.factories import make_scenario


def test_compute_label_is_deterministic_for_identical_input() -> None:
    scenario = make_scenario(seed=21, index=0)
    first = compute_label(scenario, DEFAULT_LABEL_DEFINITION)
    second = compute_label(scenario, DEFAULT_LABEL_DEFINITION)
    assert first.model_dump_json() == second.model_dump_json()


def test_compute_label_source_never_reads_assessment() -> None:
    source = inspect.getsource(compute_label)
    assert "assessment" not in source


def test_label_is_independent_of_assessment_content() -> None:
    scenario = make_scenario(seed=33, index=0)
    base_assessment = scenario.assessment

    altered_assessment = base_assessment.model_copy(
        update={
            "risk_score": 0.02,
            "risk_tier": risk_tier_for_score(0.02),
            "confidence": base_assessment.confidence.model_copy(update={"score": 0.91}),
            "narrative": "A completely different fixture narrative for this scenario.",
        }
    )
    altered_scenario = scenario.model_copy(update={"assessment": altered_assessment})

    original_label = compute_label(scenario, DEFAULT_LABEL_DEFINITION)
    altered_label = compute_label(altered_scenario, DEFAULT_LABEL_DEFINITION)

    assert original_label == altered_label


@pytest.mark.parametrize(
    (
        "signal_level",
        "is_contradictory",
        "is_incomplete",
        "expected_positive",
        "expected_severity",
        "expected_ambiguous",
        "expected_excluded",
    ),
    [
        (SignalLevel.LOW, False, False, False, SeverityClass.LOW, False, False),
        (SignalLevel.MEDIUM, False, False, False, SeverityClass.MODERATE, False, False),
        (SignalLevel.HIGH, False, False, True, SeverityClass.HIGH, False, False),
        (SignalLevel.HIGH, True, False, True, SeverityClass.HIGH, True, True),
        (SignalLevel.LOW, False, True, False, SeverityClass.LOW, True, True),
    ],
)
def test_compute_label_pinned_combinations(
    signal_level: SignalLevel,
    is_contradictory: bool,
    is_incomplete: bool,
    expected_positive: bool,
    expected_severity: SeverityClass,
    expected_ambiguous: bool,
    expected_excluded: bool,
) -> None:
    scenario = make_scenario(
        seed=41,
        index=0,
        signal_level=signal_level,
        is_contradictory=is_contradictory,
        is_incomplete=is_incomplete,
    )
    label = compute_label(scenario, DEFAULT_LABEL_DEFINITION)

    assert label.is_positive is expected_positive
    assert label.severity == expected_severity
    assert label.is_ambiguous is expected_ambiguous
    assert label.excluded is expected_excluded


def test_ambiguous_policy_separate_bucket_does_not_exclude() -> None:
    custom = LabelDefinition(
        version="labeldef-test-separate-bucket",
        positive_signal_levels=DEFAULT_LABEL_DEFINITION.positive_signal_levels,
        severity_map=DEFAULT_LABEL_DEFINITION.severity_map,
        ambiguous_policy="separate_bucket",
    )
    scenario = make_scenario(
        seed=51, index=0, signal_level=SignalLevel.HIGH, is_contradictory=True, is_incomplete=False
    )
    label = compute_label(scenario, custom)

    assert label.is_ambiguous is True
    assert label.excluded is False


def test_resolve_unknown_label_definition_version_raises() -> None:
    with pytest.raises(UnknownLabelDefinitionVersionError):
        resolve_label_definition("not-a-real-version")
