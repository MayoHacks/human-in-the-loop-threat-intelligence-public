import random

from app.schemas import EventCategory, Scenario, SignalLevel
from synthetic_data.generators.scenario_generator import generate_scenario

_CATEGORY = next(iter(EventCategory))


def _optional_fields_present(scenario: Scenario) -> dict[str, bool]:
    return {
        "entity_description": scenario.entities[0].description is not None,
        "observed_event_source_record_id": scenario.observed_events[0].source_record_id is not None,
        "evidence_source_record_id": scenario.evidence_items[-1].source_record_id is not None,
        "uncertainty_bounds": scenario.assessment.uncertainty.lower_bound is not None,
    }


def test_incomplete_flag_guarantees_at_least_one_omission() -> None:
    rng = random.Random(3)
    scenario = generate_scenario(
        rng,
        dataset_seed=3,
        index=0,
        signal_level=SignalLevel.MEDIUM,
        contradictory=False,
        incomplete=True,
        category=_CATEGORY,
    )
    presence = _optional_fields_present(scenario)
    assert not all(presence.values())


def test_complete_flag_populates_all_optional_fields() -> None:
    rng = random.Random(3)
    scenario = generate_scenario(
        rng,
        dataset_seed=3,
        index=0,
        signal_level=SignalLevel.MEDIUM,
        contradictory=False,
        incomplete=False,
        category=_CATEGORY,
    )
    presence = _optional_fields_present(scenario)
    assert all(presence.values())
