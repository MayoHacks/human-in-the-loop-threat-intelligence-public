import random

import pytest

from app.schemas import EventCategory, Scenario, SignalLevel, UncertaintyLevel, risk_tier_for_score
from synthetic_data.generators.scenario_generator import generate_scenario

_CATEGORY = next(iter(EventCategory))


def _generate(signal_level: SignalLevel, seed: int = 42) -> Scenario:
    rng = random.Random(seed)
    return generate_scenario(
        rng,
        dataset_seed=seed,
        index=0,
        signal_level=signal_level,
        contradictory=False,
        incomplete=False,
        category=_CATEGORY,
    )


def test_low_signal_has_one_evidence_item() -> None:
    scenario = _generate(SignalLevel.LOW)
    assert len(scenario.evidence_items) == 1
    assert scenario.assessment.risk_score < 0.25
    assert scenario.assessment.uncertainty.level in (
        UncertaintyLevel.HIGH,
        UncertaintyLevel.VERY_HIGH,
    )


def test_medium_signal_has_two_or_three_evidence_items() -> None:
    scenario = _generate(SignalLevel.MEDIUM)
    assert 2 <= len(scenario.evidence_items) <= 3
    assert 0.25 <= scenario.assessment.risk_score < 0.6
    assert scenario.assessment.uncertainty.level == UncertaintyLevel.MODERATE


def test_high_signal_has_four_to_six_evidence_items() -> None:
    scenario = _generate(SignalLevel.HIGH)
    assert 4 <= len(scenario.evidence_items) <= 6
    assert 0.6 <= scenario.assessment.risk_score < 0.95
    assert scenario.assessment.uncertainty.level == UncertaintyLevel.LOW


@pytest.mark.parametrize("signal_level", list(SignalLevel))
def test_risk_tier_is_always_consistent_with_score(signal_level: SignalLevel) -> None:
    scenario = _generate(signal_level)
    assert scenario.assessment.risk_tier == risk_tier_for_score(scenario.assessment.risk_score)
