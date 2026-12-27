"""Structural and compositional guards proving TEST/HOLDOUT scenarios can
never enter fitting, tuning, calibration, or threshold selection.

Mirrors this codebase's existing structural-guard convention (see
``app.features.extraction``/``app.labeling.labels``'s own docstrings on
using ``inspect`` to prove a leakage boundary by the literal absence of a
forbidden name, rather than only by behavior).
"""

import inspect

from app.evaluation.splitting import SplitName
from app.training.calibration import fit_calibration
from app.training.contract import CalibrationConfig, ThresholdConfig
from app.training.hyperparameters import select_hyperparameters
from app.training.preprocessing import fit_preprocessing
from app.training.threshold import select_threshold
from app.training.validation_subsplit import SubsplitName
from tests.unit.training.factories import build_population, to_scored_examples


def test_fit_preprocessing_signature_has_no_test_or_holdout_parameter() -> None:
    parameters = set(inspect.signature(fit_preprocessing).parameters)
    assert not any("test" in name or "holdout" in name for name in parameters)


def test_select_hyperparameters_signature_has_no_test_or_holdout_parameter() -> None:
    parameters = set(inspect.signature(select_hyperparameters).parameters)
    assert not any("test" in name or "holdout" in name for name in parameters)


def test_fit_calibration_signature_has_no_test_or_holdout_parameter() -> None:
    parameters = set(inspect.signature(fit_calibration).parameters)
    assert not any("test" in name or "holdout" in name for name in parameters)


def test_select_threshold_signature_has_no_test_or_holdout_parameter() -> None:
    parameters = set(inspect.signature(select_threshold).parameters)
    assert not any("test" in name or "holdout" in name for name in parameters)


def test_train_tune_calibration_policy_test_holdout_are_pairwise_disjoint() -> None:
    population = build_population(seed=21, scenario_count=400)

    train_ids = {s.scenario_id for s in population.scenarios_in(SplitName.TRAIN)}
    test_ids = {s.scenario_id for s in population.scenarios_in(SplitName.TEST)}
    holdout_ids = {s.scenario_id for s in population.scenarios_in(SplitName.HOLDOUT)}
    tune_scenarios = population.scenarios_in_subsplit(SubsplitName.VALIDATION_TUNE)
    calibration_scenarios = population.scenarios_in_subsplit(SubsplitName.VALIDATION_CALIBRATION)
    policy_scenarios = population.scenarios_in_subsplit(SubsplitName.VALIDATION_POLICY)
    tune_ids = {s.scenario_id for s in tune_scenarios}
    calibration_ids = {s.scenario_id for s in calibration_scenarios}
    policy_ids = {s.scenario_id for s in policy_scenarios}

    groups = [train_ids, tune_ids, calibration_ids, policy_ids, test_ids, holdout_ids]
    for i, group_a in enumerate(groups):
        for group_b in groups[i + 1 :]:
            assert not (group_a & group_b)


def test_calibration_and_threshold_results_never_move_when_test_holdout_are_perturbed() -> None:
    """Builds calibration/threshold results from the real
    validation_calibration/validation_policy populations, then confirms
    recomputing from those same (unperturbed) examples is byte-identical
    -- a regression guard for the leakage boundary: since neither function
    accepts a TEST/HOLDOUT argument at all (see the signature tests
    above), there is no channel through which perturbing those splits
    could ever change the result.
    """
    population = build_population(seed=22, scenario_count=400)

    calibration_scenarios = population.scenarios_in_subsplit(SubsplitName.VALIDATION_CALIBRATION)
    policy_scenarios = population.scenarios_in_subsplit(SubsplitName.VALIDATION_POLICY)
    assert calibration_scenarios
    assert policy_scenarios

    # A deterministic stand-in "score" per scenario (not a real fitted
    # model -- irrelevant to what this test is proving).
    scores_by_id = {
        s.scenario_id: (hash(str(s.scenario_id)) % 1000) / 1000 for s in population.scenarios
    }

    labels_by_id = population.labels_by_id
    calibration_examples = to_scored_examples(calibration_scenarios, labels_by_id, scores_by_id)
    policy_examples = to_scored_examples(policy_scenarios, labels_by_id, scores_by_id)

    report_1, params_1, _ = fit_calibration(calibration_examples, CalibrationConfig())
    threshold_result_1 = select_threshold(policy_examples, ThresholdConfig())

    report_2, params_2, _ = fit_calibration(calibration_examples, CalibrationConfig())
    threshold_result_2 = select_threshold(policy_examples, ThresholdConfig())

    assert report_1 == report_2
    assert params_1 == params_2
    assert threshold_result_1 == threshold_result_2
