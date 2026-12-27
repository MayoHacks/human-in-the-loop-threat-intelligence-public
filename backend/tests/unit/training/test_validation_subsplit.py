from datetime import datetime
from uuid import UUID

import pytest

from app.evaluation.splitting import SplitName
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION
from app.training.contract import ValidationSubsplitConfig
from app.training.validation_subsplit import SubsplitName, split_validation_subsets
from tests.unit.training.factories import build_population


def test_split_validation_subsets_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="empty"):
        split_validation_subsets([], DEFAULT_LABEL_DEFINITION, ValidationSubsplitConfig())


def test_every_validation_scenario_assigned_exactly_once() -> None:
    population = build_population(seed=11, scenario_count=400)
    validation_scenarios = population.scenarios_in(SplitName.VALIDATION)
    assert {s.scenario_id for s in validation_scenarios} == set(
        population.subsplit_assignments.keys()
    )


def test_subsplit_contiguous_temporal_ordering() -> None:
    population = build_population(seed=12, scenario_count=400)
    by_id = {s.scenario_id: s for s in population.scenarios}

    def _times(name: SubsplitName) -> list[datetime]:
        return [
            by_id[sid].generated_at
            for sid, assigned in population.subsplit_assignments.items()
            if assigned is name
        ]

    tune_times = _times(SubsplitName.VALIDATION_TUNE)
    calibration_times = _times(SubsplitName.VALIDATION_CALIBRATION)
    policy_times = _times(SubsplitName.VALIDATION_POLICY)

    assert tune_times and calibration_times and policy_times
    assert max(tune_times) <= min(calibration_times)
    assert max(calibration_times) <= min(policy_times)


def test_scenario_isolation_between_subsplits() -> None:
    population = build_population(seed=13, scenario_count=400)
    by_subsplit: dict[SubsplitName, set[UUID]] = {}
    for scenario_id, subsplit in population.subsplit_assignments.items():
        by_subsplit.setdefault(subsplit, set()).add(scenario_id)

    tune_ids = by_subsplit.get(SubsplitName.VALIDATION_TUNE, set())
    calibration_ids = by_subsplit.get(SubsplitName.VALIDATION_CALIBRATION, set())
    policy_ids = by_subsplit.get(SubsplitName.VALIDATION_POLICY, set())

    assert not (tune_ids & calibration_ids)
    assert not (tune_ids & policy_ids)
    assert not (calibration_ids & policy_ids)


def test_empty_subsplit_produces_warning() -> None:
    population = build_population(seed=14, scenario_count=400)
    validation_scenarios = population.scenarios_in(SplitName.VALIDATION)
    tiny_validation = validation_scenarios[:2]

    _assignments, warnings = split_validation_subsets(
        tiny_validation, DEFAULT_LABEL_DEFINITION, ValidationSubsplitConfig()
    )
    assert any(w.code == "validation_subsplit_empty" for w in warnings)
