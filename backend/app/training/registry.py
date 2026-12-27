"""Lookup of known ``HyperparameterGrid`` and ``TrainingConfig`` versions
(ADR-0012).

Mirrors the flat, explicit dict-lookup pattern used by
``app.features.registry``/``app.labeling.registry``: every known
hyperparameter grid and training config is registered here by hand,
rather than via dynamic discovery. A caller (CLI/service) only ever
passes a version string, never inline hyperparameters.

The logistic-regression axis lists below are the only hyperparameter
search space defined in Phase 4B (ADR-0012): ``C in {0.01, 0.1, 1.0, 10.0}``
crossed with ``class_weight in {None, "balanced"}`` -- 8 candidates, well
under ``MAX_HYPERPARAMETER_TRIALS``.
"""

import itertools

from app.training.contract import (
    AbstentionConfig,
    AlgorithmId,
    CalibrationConfig,
    HyperparameterCandidate,
    HyperparameterGrid,
    ThresholdConfig,
    TrainingConfig,
    ValidationSubsplitConfig,
)

_LOGISTIC_REGRESSION_C_VALUES: tuple[float, ...] = (0.01, 0.1, 1.0, 10.0)
_LOGISTIC_REGRESSION_CLASS_WEIGHTS: tuple[str | None, ...] = (None, "balanced")

DEFAULT_LOGISTIC_REGRESSION_GRID = HyperparameterGrid(
    algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
    version="loggrid-2026.1",
    candidates=tuple(
        HyperparameterCandidate(values={"C": c, "class_weight": class_weight})
        for c, class_weight in itertools.product(
            _LOGISTIC_REGRESSION_C_VALUES, _LOGISTIC_REGRESSION_CLASS_WEIGHTS
        )
    ),
)

_KNOWN_HYPERPARAMETER_GRIDS: dict[str, HyperparameterGrid] = {
    DEFAULT_LOGISTIC_REGRESSION_GRID.version: DEFAULT_LOGISTIC_REGRESSION_GRID,
}


class UnknownHyperparameterGridVersionError(Exception):
    """Raised when a requested hyperparameter-grid version has no registered definition."""


def resolve_hyperparameter_grid(version: str) -> HyperparameterGrid:
    try:
        return _KNOWN_HYPERPARAMETER_GRIDS[version]
    except KeyError:
        raise UnknownHyperparameterGridVersionError(version) from None


DEFAULT_TRAINING_CONFIG = TrainingConfig(
    version="trainconfig-2026.1",
    algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
    algorithm_version="logreg-2026.1",
    hyperparameter_grid=DEFAULT_LOGISTIC_REGRESSION_GRID,
    validation_subsplit_config=ValidationSubsplitConfig(),
    calibration_config=CalibrationConfig(),
    threshold_config=ThresholdConfig(),
    abstention_config=AbstentionConfig(),
    seed=0,
)

_KNOWN_TRAINING_CONFIGS: dict[str, TrainingConfig] = {
    DEFAULT_TRAINING_CONFIG.version: DEFAULT_TRAINING_CONFIG,
}


class UnknownTrainingConfigVersionError(Exception):
    """Raised when a requested training-config version has no registered definition."""


def resolve_training_config(version: str) -> TrainingConfig:
    try:
        return _KNOWN_TRAINING_CONFIGS[version]
    except KeyError:
        raise UnknownTrainingConfigVersionError(version) from None
