"""Model-independent training contract and typed configuration (ADR-0012).

Mirrors ``app.evaluation``'s style of frozen, versioned Pydantic
configuration objects. Every configuration type here is deliberately
plain data -- no callable, no ``sklearn`` object, no repository/DB
reference -- so a ``TrainingConfig`` is itself serializable, comparable,
and safe to persist verbatim (``model_dump()``), the same guarantee
``MetricsConfig``/``SplitConfig`` already give Phase 4A.

``AlgorithmId`` has exactly one member in Phase 4B (``LOGISTIC_REGRESSION``)
by design, per ADR-0012: the contract is shaped so a second algorithm is a
purely additive registry entry later, not a redesign, but no such second
algorithm is introduced here.
"""

from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_HYPERPARAMETER_TRIALS = 16
_FRACTION_SUM_EPSILON = 1e-9


class AlgorithmId(StrEnum):
    """Registered trainable algorithms. Exactly one member in Phase 4B.

    Future algorithms are added here in a separately approved phase;
    nothing else in this contract assumes there is only ever one member.
    """

    LOGISTIC_REGRESSION = "logistic_regression"


class HyperparameterCandidate(BaseModel):
    """One point in a hyperparameter grid.

    ``values`` is intentionally untyped beyond the JSON-safe scalar union
    -- the meaning of each key is algorithm-specific and validated by the
    algorithm's own fitting code (``app.training.hyperparameters``), not
    by this contract type.
    """

    model_config = ConfigDict(frozen=True)

    values: dict[str, float | int | str | None]


class HyperparameterGrid(BaseModel):
    """A named, versioned, bounded set of hyperparameter candidates to
    search over.

    Candidate order is the tie-break used by hyperparameter selection
    (lowest index wins a tie) -- see ``app.training.hyperparameters``.
    """

    model_config = ConfigDict(frozen=True)

    algorithm_id: AlgorithmId
    version: str
    candidates: tuple[HyperparameterCandidate, ...]

    @model_validator(mode="after")
    def _check_candidate_count(self) -> Self:
        if not 1 <= len(self.candidates) <= MAX_HYPERPARAMETER_TRIALS:
            raise ValueError(
                f"HyperparameterGrid must declare between 1 and {MAX_HYPERPARAMETER_TRIALS} "
                f"candidates, got {len(self.candidates)}"
            )
        return self


class ValidationSubsplitConfig(BaseModel):
    """Fractions partitioning Phase 4A's ``VALIDATION`` split into the
    three training-owned carve-outs (ADR-0012): ``validation_tune``,
    ``validation_calibration``, ``validation_policy``.
    """

    model_config = ConfigDict(frozen=True)

    tune_fraction: float = 0.5
    calibration_fraction: float = 0.3
    policy_fraction: float = 0.2

    @model_validator(mode="after")
    def _check_fractions(self) -> Self:
        fractions = {
            "tune_fraction": self.tune_fraction,
            "calibration_fraction": self.calibration_fraction,
            "policy_fraction": self.policy_fraction,
        }
        non_positive = {name: value for name, value in fractions.items() if value <= 0.0}
        if non_positive:
            raise ValueError(f"validation subsplit fractions must be positive, got: {non_positive}")
        total = sum(fractions.values())
        if abs(total - 1.0) > _FRACTION_SUM_EPSILON:
            raise ValueError(
                "tune_fraction + calibration_fraction + policy_fraction must sum to "
                f"1.0, got {total}"
            )
        return self


class CalibrationConfig(BaseModel):
    """Sigmoid-only calibration policy and its minimum-support gate
    (ADR-0012). Isotonic calibration is explicitly deferred -- ``method``
    has exactly one allowed value in Phase 4B.
    """

    model_config = ConfigDict(frozen=True)

    method: Literal["sigmoid"] = "sigmoid"
    min_total_samples: int = Field(default=30, ge=1)
    min_positive_count: int = Field(default=5, ge=1)
    min_negative_count: int = Field(default=5, ge=1)
    min_scenario_count: int = Field(default=30, ge=1)


class ThresholdConfig(BaseModel):
    """Deterministic threshold-selection policy, fit on ``validation_policy``
    only. See ``app.training.threshold`` for the tie-break rule."""

    model_config = ConfigDict(frozen=True)

    objective: Literal["max_f1", "youden_j", "recall_at_min_precision"] = "max_f1"
    min_precision: float | None = None

    @model_validator(mode="after")
    def _check_min_precision_required(self) -> Self:
        if self.objective == "recall_at_min_precision" and self.min_precision is None:
            raise ValueError("min_precision is required when objective is recall_at_min_precision")
        return self


class AbstentionConfig(BaseModel):
    """Bounded, deterministic uncertainty/abstention thresholds
    (ADR-0012). See ``app.training.abstention`` for the five checks these
    parameterize.

    ``extra="forbid"``: this type is also used to strictly validate a
    model artifact's embedded abstention policy on load (ADR-0012 Task
    #7) -- an unknown extra key must be rejected, never silently ignored.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    margin_epsilon: float = Field(default=0.05, ge=0.0)
    min_calibration_bin_support: int = Field(default=5, ge=0)
    max_missing_feature_fraction: float = Field(default=0.4, ge=0.0, le=1.0)
    ood_iqr_multiplier: float = Field(default=3.0, gt=0.0)


class TrainingConfig(BaseModel):
    """A named, versioned bundle of every configuration choice a training
    run needs, registered by version in ``app.training.registry`` -- a
    caller only ever passes a ``config_version`` string, never inline
    hyperparameters or free-form config."""

    model_config = ConfigDict(frozen=True)

    version: str
    algorithm_id: AlgorithmId
    algorithm_version: str
    hyperparameter_grid: HyperparameterGrid
    validation_subsplit_config: ValidationSubsplitConfig
    calibration_config: CalibrationConfig
    threshold_config: ThresholdConfig
    abstention_config: AbstentionConfig
    seed: int


class ScoredExample(BaseModel):
    """One example's raw or calibrated score alongside its ground-truth
    label, for hyperparameter selection, calibration fitting, and
    threshold selection -- all of which operate on this shape rather than
    a full ``EvaluationCase``/``PredictionResult`` pair, since none of
    them need the raw domain records or a ``Predictor`` identity."""

    model_config = ConfigDict(frozen=True)

    scenario_id: UUID
    score: float = Field(ge=0.0, le=1.0)
    is_positive: bool
