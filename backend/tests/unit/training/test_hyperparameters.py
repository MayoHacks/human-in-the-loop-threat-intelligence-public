import pytest

from app.training.contract import AlgorithmId, HyperparameterCandidate, HyperparameterGrid
from app.training.hyperparameters import (
    UnsupportedAlgorithmError,
    fit_logistic_regression,
    select_hyperparameters,
)

_FEATURES = [[0.0, 0.0], [0.1, 0.2], [1.0, 0.9], [0.9, 1.0], [0.2, 0.1], [-0.1, -0.2]]
_LABELS = [False, False, True, True, False, False]


def test_fit_logistic_regression_is_deterministic_for_a_fixed_seed() -> None:
    candidate = HyperparameterCandidate(values={"C": 1.0})
    coef_a, intercept_a = fit_logistic_regression(candidate, _FEATURES, _LABELS, seed=42)
    coef_b, intercept_b = fit_logistic_regression(candidate, _FEATURES, _LABELS, seed=42)
    assert coef_a == coef_b
    assert intercept_a == intercept_b


def test_fit_logistic_regression_rejects_unknown_hyperparameter_key() -> None:
    candidate = HyperparameterCandidate(values={"C": 1.0, "unsupported_key": 1})
    with pytest.raises(UnsupportedAlgorithmError):
        fit_logistic_regression(candidate, _FEATURES, _LABELS, seed=0)


def test_fit_logistic_regression_rejects_invalid_class_weight() -> None:
    candidate = HyperparameterCandidate(values={"C": 1.0, "class_weight": "bogus"})
    with pytest.raises(UnsupportedAlgorithmError):
        fit_logistic_regression(candidate, _FEATURES, _LABELS, seed=0)


def test_select_hyperparameters_deterministic_tie_break_picks_lowest_index() -> None:
    """Two identical candidates always tie on PR-AUC; the lowest index
    must win (grid order is itself the tie-break)."""
    candidate = HyperparameterCandidate(values={"C": 1.0})
    grid = HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        version="test-tie",
        candidates=(candidate, candidate, candidate),
    )
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=7)
    assert result.chosen_index == 0


def test_select_hyperparameters_is_reproducible_for_a_fixed_seed() -> None:
    grid = HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        version="test-repro",
        candidates=(
            HyperparameterCandidate(values={"C": 0.1}),
            HyperparameterCandidate(values={"C": 10.0}),
        ),
    )
    first = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=13)
    second = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=13)
    assert first.chosen_index == second.chosen_index
    assert first.coef == second.coef
    assert first.intercept == second.intercept
    # Fixed inputs and seed must produce identical trial results too, not
    # just an identical winner -- HyperparameterTrialResult is a frozen
    # dataclass, so tuple equality compares every field.
    assert first.trial_results == second.trial_results


def _default_grid(version: str = "test-trials") -> HyperparameterGrid:
    return HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        version=version,
        candidates=(
            HyperparameterCandidate(values={"C": 0.01}),
            HyperparameterCandidate(values={"C": 0.1}),
            HyperparameterCandidate(values={"C": 1.0}),
            HyperparameterCandidate(values={"C": 10.0}),
        ),
    )


def test_trial_results_has_exactly_one_entry_per_candidate() -> None:
    grid = _default_grid()
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)
    assert len(result.trial_results) == len(grid.candidates)


def test_trial_results_candidate_index_unique_and_deterministically_ordered() -> None:
    grid = _default_grid()
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)
    indices = [trial.candidate_index for trial in result.trial_results]
    assert indices == list(range(len(grid.candidates)))


def test_chosen_index_references_an_existing_trial_result() -> None:
    grid = _default_grid()
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)
    chosen_trial = result.trial_results[result.chosen_index]
    assert chosen_trial.candidate_index == result.chosen_index


def test_chosen_trial_pr_auc_matches_top_level_selected_pr_auc() -> None:
    grid = _default_grid()
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)
    chosen_trial = result.trial_results[result.chosen_index]
    assert chosen_trial.pr_auc == result.pr_auc


def test_chosen_trial_hyperparameters_match_selected_configuration() -> None:
    grid = _default_grid()
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)
    chosen_trial = result.trial_results[result.chosen_index]
    assert chosen_trial.hyperparameters == result.chosen_candidate.values


def test_tie_break_still_picks_lowest_index_with_full_trial_results_present() -> None:
    """Extends the existing tie-break test: trial_results must be fully
    populated (one entry per candidate) even though the tie-break itself
    is unchanged."""
    candidate = HyperparameterCandidate(values={"C": 1.0})
    grid = HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        version="test-tie-with-trials",
        candidates=(candidate, candidate, candidate),
    )
    result = select_hyperparameters(grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=7)
    assert result.chosen_index == 0
    assert len(result.trial_results) == 3
    assert result.trial_results[0].pr_auc == result.trial_results[1].pr_auc == result.pr_auc


def test_undefined_pr_auc_trials_carry_a_reason_and_never_win() -> None:
    """When validation_tune has no positive example, every candidate's
    PR-AUC is the undefined-metric fallback (0.0) with a reason recorded
    -- never silently indistinguishable from a genuinely-computed 0.0."""
    grid = _default_grid()
    no_positive_tune_labels = [False] * len(_LABELS)
    result = select_hyperparameters(
        grid, _FEATURES, _LABELS, _FEATURES, no_positive_tune_labels, seed=1
    )
    for trial in result.trial_results:
        assert trial.pr_auc == 0.0
        assert trial.pr_auc_undefined_reason is not None


def test_select_hyperparameters_rejects_grid_with_unsupported_candidate() -> None:
    """A candidate outside the approved hyperparameter allowlist is
    rejected before any trial result can be constructed from it -- a
    caller cannot smuggle an arbitrary hyperparameter through the grid."""
    bad_grid = HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        version="test-bad-candidate",
        candidates=(
            HyperparameterCandidate(values={"C": 1.0}),
            HyperparameterCandidate(values={"C": 1.0, "not_an_approved_key": True}),
        ),
    )
    with pytest.raises(UnsupportedAlgorithmError):
        select_hyperparameters(bad_grid, _FEATURES, _LABELS, _FEATURES, _LABELS, seed=1)


def test_no_test_or_holdout_parameter_accepted_by_select_hyperparameters() -> None:
    """Structural leakage guard, consistent with
    tests/unit/training/test_leakage.py's convention: the function
    signature itself has no channel for TEST/HOLDOUT data, unchanged by
    this trial_results extension."""
    import inspect

    parameters = set(inspect.signature(select_hyperparameters).parameters)
    assert not any("test" in name or "holdout" in name for name in parameters)
