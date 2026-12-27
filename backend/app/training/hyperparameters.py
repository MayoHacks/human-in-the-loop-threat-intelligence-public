"""Bounded grid-search hyperparameter selection (ADR-0012).

Grid search only, no k-fold: ``app.evaluation.splitting.split_dataset``
and ``app.training.validation_subsplit.split_validation_subsets`` are
purely temporal/ordered, so re-splitting into folds would either ignore
that ordering or require a second, unjustified temporal-CV scheme.

This is the only module in ``app.training`` that constructs a real
``sklearn.linear_model.LogisticRegression`` estimator. The fitted
``coef_``/``intercept_`` are extracted into plain floats immediately;
no estimator object crosses this module's boundary or is ever persisted
(ADR-0012's model-artifact trust boundary).

Selection is by PR-AUC on ``validation_tune`` only -- these functions
take exactly the ``(X, y)`` arrays a caller passes in, so calling them
with anything other than ``TRAIN``/``validation_tune`` data is a caller
error, not something this module can detect.
"""

from dataclasses import dataclass

from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score

from app.training._math import dot, sigmoid
from app.training.contract import AlgorithmId, HyperparameterCandidate, HyperparameterGrid

_SOLVER = "lbfgs"
_MAX_ITER = 1000


class UnsupportedAlgorithmError(Exception):
    """Raised when a ``HyperparameterGrid``/candidate names an algorithm this
    module does not implement."""


def _check_logistic_regression(algorithm_id: AlgorithmId) -> None:
    if algorithm_id != AlgorithmId.LOGISTIC_REGRESSION:
        raise UnsupportedAlgorithmError(
            f"app.training.hyperparameters only implements {AlgorithmId.LOGISTIC_REGRESSION!r}, "
            f"got {algorithm_id!r}"
        )


def fit_logistic_regression(
    candidate: HyperparameterCandidate,
    features: list[list[float]],
    labels: list[bool],
    seed: int,
) -> tuple[tuple[float, ...], float]:
    """Fits one logistic-regression candidate on ``(features, labels)``.

    Returns ``(coef, intercept)`` as plain floats -- the fitted
    ``LogisticRegression`` estimator itself is discarded immediately after
    this call and never returned or persisted.

    Raises ``UnsupportedAlgorithmError`` if ``candidate.values`` is not a
    recognized logistic-regression hyperparameter shape (only ``C`` and
    ``class_weight`` are supported in Phase 4B).
    """
    allowed_keys = {"C", "class_weight"}
    unknown_keys = set(candidate.values) - allowed_keys
    if unknown_keys:
        raise UnsupportedAlgorithmError(
            f"unsupported logistic-regression hyperparameter keys: {sorted(unknown_keys)}"
        )

    c_value = candidate.values.get("C", 1.0)
    class_weight = candidate.values.get("class_weight")
    if not isinstance(c_value, (int, float)):
        raise UnsupportedAlgorithmError(f"hyperparameter 'C' must be numeric, got {c_value!r}")
    if class_weight is not None and class_weight != "balanced":
        raise UnsupportedAlgorithmError(
            f"hyperparameter 'class_weight' must be None or 'balanced', got {class_weight!r}"
        )

    model = LogisticRegression(
        C=float(c_value),
        class_weight=class_weight,
        random_state=seed,
        solver=_SOLVER,
        max_iter=_MAX_ITER,
    )
    model.fit(features, labels)
    coef = tuple(float(value) for value in model.coef_[0])
    intercept = float(model.intercept_[0])
    return coef, intercept


def predict_raw_score(
    coef: tuple[float, ...], intercept: float, scaled_features: list[float]
) -> float:
    """Computes ``sigmoid(dot(coef, scaled_features) + intercept)`` -- the
    raw (uncalibrated) score for one already-preprocessed feature row,
    given a fitted candidate's coefficients.

    Public so callers orchestrating a full training run (e.g.
    ``app.services.training.StartTrainingRun``, which must score
    ``validation_calibration``/``validation_policy`` rows with the
    selected candidate's fitted parameters before calibration/threshold
    fitting exist) never need to duplicate this module's internal
    sigmoid/dot computation themselves.
    """
    return sigmoid(dot(coef, scaled_features) + intercept)


_PR_AUC_UNDEFINED_REASON = "no positive example in validation_tune labels"


def _safe_pr_auc(labels: list[bool], scores: list[float]) -> tuple[float, str | None]:
    """PR-AUC (average precision) and an undefined-reason string.

    Returns ``(0.0, _PR_AUC_UNDEFINED_REASON)`` when undefined (no
    positive example in ``labels``) -- undefined is treated as the worst
    possible score so it can never win a selection, rather than raising
    and aborting the whole grid search over one degenerate tune split.
    Otherwise returns ``(average_precision_score(...), None)``.
    """
    if not any(labels):
        return 0.0, _PR_AUC_UNDEFINED_REASON
    return float(average_precision_score(labels, scores)), None


@dataclass(frozen=True)
class HyperparameterTrialResult:
    """One evaluated grid candidate's PR-AUC on ``validation_tune``.

    Built directly from the fit ``select_hyperparameters`` already
    performs for every candidate in its search loop -- never a duplicate
    refit. ``pr_auc_undefined_reason`` is non-``None`` exactly when
    ``pr_auc`` is the undefined-metric fallback (``0.0``, no positive
    example among the tune labels), mirroring
    ``app.evaluation.metrics.MetricValue``'s ``value``/``undefined_reason``
    convention without importing that (evaluation-only) type here.
    """

    candidate_index: int
    hyperparameters: dict[str, float | int | str | None]
    pr_auc: float
    pr_auc_undefined_reason: str | None = None


class HyperparameterSelectionResult:
    """The outcome of one grid search: which candidate was chosen, its
    PR-AUC on ``validation_tune``, the coefficients from refitting that
    candidate on ``TRAIN`` only (not ``TRAIN + validation_tune``), and the
    full per-candidate trial sweep that produced that choice."""

    def __init__(
        self,
        *,
        chosen_index: int,
        chosen_candidate: HyperparameterCandidate,
        pr_auc: float,
        coef: tuple[float, ...],
        intercept: float,
        trial_results: tuple[HyperparameterTrialResult, ...],
    ) -> None:
        self.chosen_index = chosen_index
        self.chosen_candidate = chosen_candidate
        self.pr_auc = pr_auc
        self.coef = coef
        self.intercept = intercept
        self.trial_results = trial_results


def select_hyperparameters(
    grid: HyperparameterGrid,
    train_features: list[list[float]],
    train_labels: list[bool],
    tune_features: list[list[float]],
    tune_labels: list[bool],
    seed: int,
) -> HyperparameterSelectionResult:
    """Fits every candidate in ``grid`` on ``(train_features, train_labels)``,
    scores it by PR-AUC on ``(tune_features, tune_labels)``, and refits the
    best candidate on ``TRAIN`` only for the final coefficients.

    Deterministic tie-break: the lowest candidate index wins a tie (grid
    order is itself the tie-break) -- enforced by only updating ``best``
    on a strictly greater PR-AUC.
    """
    _check_logistic_regression(grid.algorithm_id)

    trial_results: list[HyperparameterTrialResult] = []
    best_index: int | None = None
    best_pr_auc = float("-inf")
    for index, candidate in enumerate(grid.candidates):
        coef, intercept = fit_logistic_regression(candidate, train_features, train_labels, seed)
        tune_scores = [sigmoid(dot(coef, row) + intercept) for row in tune_features]
        pr_auc, undefined_reason = _safe_pr_auc(tune_labels, tune_scores)
        trial_results.append(
            HyperparameterTrialResult(
                candidate_index=index,
                hyperparameters=dict(candidate.values),
                pr_auc=pr_auc,
                pr_auc_undefined_reason=undefined_reason,
            )
        )
        if pr_auc > best_pr_auc:
            best_pr_auc = pr_auc
            best_index = index

    assert best_index is not None  # grid always has >= 1 candidate (HyperparameterGrid validator)
    chosen_candidate = grid.candidates[best_index]
    final_coef, final_intercept = fit_logistic_regression(
        chosen_candidate, train_features, train_labels, seed
    )
    return HyperparameterSelectionResult(
        chosen_index=best_index,
        chosen_candidate=chosen_candidate,
        pr_auc=best_pr_auc,
        coef=final_coef,
        intercept=final_intercept,
        trial_results=tuple(trial_results),
    )
