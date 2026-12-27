from synthetic_data.generators.scenario_generator import COMBINATIONS, generate_dataset


def test_count_12_covers_every_combination() -> None:
    scenarios = generate_dataset(seed=42, count=12)
    seen = {(s.signal_level, s.is_contradictory, s.is_incomplete) for s in scenarios}
    assert seen == set(COMBINATIONS)


def test_dataset_spans_multiple_event_categories() -> None:
    scenarios = generate_dataset(seed=42, count=12)
    categories = {event.category for scenario in scenarios for event in scenario.observed_events}
    assert len(categories) >= 5
