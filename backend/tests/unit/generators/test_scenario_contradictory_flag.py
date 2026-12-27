import random

from app.schemas import CorroborationStatus, EventCategory, SignalLevel, UncertaintyLevel
from synthetic_data.generators.scenario_generator import generate_scenario

_CATEGORY = next(iter(EventCategory))


def test_contradictory_flag_produces_contradicted_evidence_pair() -> None:
    rng = random.Random(1)
    scenario = generate_scenario(
        rng,
        dataset_seed=1,
        index=0,
        signal_level=SignalLevel.LOW,
        contradictory=True,
        incomplete=False,
        category=_CATEGORY,
    )
    contradicted = [
        item
        for item in scenario.evidence_items
        if item.corroboration_status == CorroborationStatus.CONTRADICTED
    ]
    assert len(contradicted) >= 2
    assert any(str(other.evidence_id) in contradicted[0].content for other in contradicted[1:])


def test_contradictory_flag_forces_high_uncertainty() -> None:
    rng = random.Random(1)
    scenario = generate_scenario(
        rng,
        dataset_seed=1,
        index=0,
        signal_level=SignalLevel.HIGH,
        contradictory=True,
        incomplete=False,
        category=_CATEGORY,
    )
    assert scenario.assessment.uncertainty.level == UncertaintyLevel.VERY_HIGH


def test_non_contradictory_scenario_has_no_contradicted_evidence() -> None:
    rng = random.Random(1)
    scenario = generate_scenario(
        rng,
        dataset_seed=1,
        index=0,
        signal_level=SignalLevel.HIGH,
        contradictory=False,
        incomplete=False,
        category=_CATEGORY,
    )
    assert all(
        item.corroboration_status != CorroborationStatus.CONTRADICTED
        for item in scenario.evidence_items
    )
