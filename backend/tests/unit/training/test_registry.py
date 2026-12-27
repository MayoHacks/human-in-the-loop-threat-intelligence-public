import pytest

from app.training.registry import (
    DEFAULT_LOGISTIC_REGRESSION_GRID,
    DEFAULT_TRAINING_CONFIG,
    UnknownHyperparameterGridVersionError,
    UnknownTrainingConfigVersionError,
    resolve_hyperparameter_grid,
    resolve_training_config,
)


def test_default_grid_has_eight_candidates() -> None:
    # 4 C values x 2 class_weight values, per ADR-0012.
    assert len(DEFAULT_LOGISTIC_REGRESSION_GRID.candidates) == 8


def test_resolve_hyperparameter_grid_known_version() -> None:
    grid = resolve_hyperparameter_grid(DEFAULT_LOGISTIC_REGRESSION_GRID.version)
    assert grid is DEFAULT_LOGISTIC_REGRESSION_GRID


def test_resolve_hyperparameter_grid_unknown_version_raises() -> None:
    with pytest.raises(UnknownHyperparameterGridVersionError):
        resolve_hyperparameter_grid("does-not-exist")


def test_resolve_training_config_known_version() -> None:
    config = resolve_training_config(DEFAULT_TRAINING_CONFIG.version)
    assert config is DEFAULT_TRAINING_CONFIG


def test_resolve_training_config_unknown_version_raises() -> None:
    with pytest.raises(UnknownTrainingConfigVersionError):
        resolve_training_config("does-not-exist")
