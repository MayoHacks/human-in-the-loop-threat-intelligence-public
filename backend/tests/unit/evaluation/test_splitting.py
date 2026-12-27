import math

import pytest

from app.evaluation.splitting import SplitConfig, SplitName, split_dataset
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition
from app.labeling.labels import compute_label
from app.schemas.enums import SignalLevel
from app.schemas.scenario import Scenario
from synthetic_data.generators.scenario_generator import generate_dataset


def test_split_dataset_assigns_every_scenario_exactly_once() -> None:
    scenarios = generate_dataset(seed=101, count=400)
    split_assignments, _warnings = split_dataset(scenarios, DEFAULT_LABEL_DEFINITION, SplitConfig())

    input_ids = {s.scenario_id for s in scenarios}
    assert set(split_assignments.keys()) == input_ids
    assert len(split_assignments) == len(scenarios)

    grouped: dict[SplitName, int] = {}
    for split in split_assignments.values():
        grouped[split] = grouped.get(split, 0) + 1
    assert sum(grouped.values()) == len(scenarios)


def test_split_dataset_populates_every_proportioned_split_at_default_config() -> None:
    scenarios = generate_dataset(seed=202, count=400)
    split_assignments, _warnings = split_dataset(scenarios, DEFAULT_LABEL_DEFINITION, SplitConfig())
    present = set(split_assignments.values())
    for split_name in (SplitName.TRAIN, SplitName.VALIDATION, SplitName.TEST, SplitName.HOLDOUT):
        assert split_name in present


def test_train_scenarios_never_generated_after_test_scenarios() -> None:
    scenarios = generate_dataset(seed=303, count=400)
    split_assignments, _warnings = split_dataset(scenarios, DEFAULT_LABEL_DEFINITION, SplitConfig())
    by_id = {s.scenario_id: s for s in scenarios}

    train_times = [
        by_id[sid].generated_at
        for sid, split in split_assignments.items()
        if split is SplitName.TRAIN
    ]
    test_times = [
        by_id[sid].generated_at
        for sid, split in split_assignments.items()
        if split is SplitName.TEST
    ]
    assert train_times
    assert test_times
    # The temporal split sorts the whole non-excluded population ascending
    # and cuts it into contiguous index ranges (train indices strictly
    # precede test indices), so every train timestamp is <= every test
    # timestamp -- see splitting.py's own docstring for the honesty note
    # about why this ordering doesn't yet protect against a real leak.
    assert max(train_times) <= min(test_times)


def test_class_imbalance_warning_for_skewed_dataset() -> None:
    pool = generate_dataset(seed=404, count=300)

    def _clean(level: SignalLevel) -> list[Scenario]:
        return [
            s
            for s in pool
            if s.signal_level == level and not s.is_contradictory and not s.is_incomplete
        ]

    scenarios = _clean(SignalLevel.HIGH)[:9] + _clean(SignalLevel.LOW)[:1]
    assert len(scenarios) == 10

    _split_assignments, warnings = split_dataset(scenarios, DEFAULT_LABEL_DEFINITION, SplitConfig())
    assert any(w.code == "class_imbalance" for w in warnings)


def test_split_dataset_raises_when_every_scenario_excluded() -> None:
    pool = generate_dataset(seed=505, count=200)
    all_contradictory = [s for s in pool if s.is_contradictory][:20]
    assert all_contradictory

    exclude_all = LabelDefinition(
        version="labeldef-test-exclude-all",
        positive_signal_levels=DEFAULT_LABEL_DEFINITION.positive_signal_levels,
        severity_map=DEFAULT_LABEL_DEFINITION.severity_map,
        ambiguous_policy="exclude",
    )
    with pytest.raises(ValueError):
        split_dataset(all_contradictory, exclude_all, SplitConfig())


def _pearson_correlation(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    variance_x = sum((x - mean_x) ** 2 for x in xs)
    variance_y = sum((y - mean_y) ** 2 for y in ys)
    if variance_x == 0.0 or variance_y == 0.0:
        return 0.0
    return covariance / math.sqrt(variance_x * variance_y)


def test_generated_at_is_not_meaningfully_correlated_with_positive_label() -> None:
    """Documents splitting.py's own honesty note: the generator draws each
    scenario's ``generated_at`` independently of ``signal_level``, so a
    temporal split does not (yet) protect against a real leak. This should
    stay true -- if it ever fails, the generator has gained real temporal
    structure and ``splitting.py``'s docstring needs to be revisited."""
    scenarios = generate_dataset(seed=606, count=300)
    ordered = sorted(scenarios, key=lambda s: (s.generated_at, s.scenario_id))
    ranks = [float(i) for i in range(len(ordered))]
    positives = [
        1.0 if compute_label(s, DEFAULT_LABEL_DEFINITION).is_positive else 0.0 for s in ordered
    ]
    correlation = _pearson_correlation(ranks, positives)
    assert abs(correlation) < 0.2
