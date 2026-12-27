import pytest
from pydantic import ValidationError

from app.training.contract import (
    MAX_HYPERPARAMETER_TRIALS,
    AlgorithmId,
    CalibrationConfig,
    HyperparameterCandidate,
    HyperparameterGrid,
    ThresholdConfig,
    ValidationSubsplitConfig,
)


def _candidate(c: float) -> HyperparameterCandidate:
    return HyperparameterCandidate(values={"C": c})


def test_hyperparameter_grid_rejects_zero_candidates() -> None:
    with pytest.raises(ValidationError):
        HyperparameterGrid(
            algorithm_id=AlgorithmId.LOGISTIC_REGRESSION, version="v1", candidates=()
        )


def test_hyperparameter_grid_rejects_too_many_candidates() -> None:
    candidates = tuple(_candidate(float(i)) for i in range(MAX_HYPERPARAMETER_TRIALS + 1))
    with pytest.raises(ValidationError):
        HyperparameterGrid(
            algorithm_id=AlgorithmId.LOGISTIC_REGRESSION, version="v1", candidates=candidates
        )


def test_hyperparameter_grid_accepts_max_candidates() -> None:
    candidates = tuple(_candidate(float(i)) for i in range(MAX_HYPERPARAMETER_TRIALS))
    grid = HyperparameterGrid(
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION, version="v1", candidates=candidates
    )
    assert len(grid.candidates) == MAX_HYPERPARAMETER_TRIALS


def test_validation_subsplit_config_requires_fractions_sum_to_one() -> None:
    with pytest.raises(ValidationError):
        ValidationSubsplitConfig(tune_fraction=0.5, calibration_fraction=0.5, policy_fraction=0.5)


def test_validation_subsplit_config_rejects_non_positive_fraction() -> None:
    with pytest.raises(ValidationError):
        ValidationSubsplitConfig(tune_fraction=0.0, calibration_fraction=0.5, policy_fraction=0.5)


def test_validation_subsplit_config_default_sums_to_one() -> None:
    config = ValidationSubsplitConfig()
    total = config.tune_fraction + config.calibration_fraction + config.policy_fraction
    assert total == pytest.approx(1.0)


def test_calibration_config_method_is_sigmoid_only() -> None:
    config = CalibrationConfig()
    assert config.method == "sigmoid"
    with pytest.raises(ValidationError):
        CalibrationConfig(method="isotonic")  # type: ignore[arg-type]


def test_threshold_config_requires_min_precision_for_recall_objective() -> None:
    with pytest.raises(ValidationError):
        ThresholdConfig(objective="recall_at_min_precision", min_precision=None)


def test_threshold_config_accepts_recall_objective_with_min_precision() -> None:
    config = ThresholdConfig(objective="recall_at_min_precision", min_precision=0.8)
    assert config.min_precision == 0.8


def test_threshold_config_default_max_f1_needs_no_min_precision() -> None:
    config = ThresholdConfig()
    assert config.objective == "max_f1"
    assert config.min_precision is None
