"""Deterministic threshold selection, fit on ``validation_policy`` only
(ADR-0012).

Candidate thresholds are the sorted set of distinct scores in the given
examples plus ``{0.0, 1.0}``; at each candidate, the confusion matrix
(predicted-positive iff ``score >= candidate``) and the configured
objective are computed against the full example set (a fixed positive/
negative denominator, the same convention ``app.evaluation.metrics``
uses for its ROC/PR curve).

Deterministic tie-break, pinned by ADR-0012's plan: among thresholds tied
on the objective value, the **highest** threshold wins (more
conservative, more abstention/human-review-biased) -- consistent with
this project's decision-support posture. Since candidates are already a
set of distinct threshold values, "highest threshold" alone resolves
every tie with no further ambiguity.

``select_threshold`` takes exactly the examples a caller passes in --
calling it with anything other than ``validation_policy`` examples is a
caller error this module cannot detect.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.training.contract import ScoredExample, ThresholdConfig


class ThresholdCandidateResult(BaseModel):
    """One swept candidate threshold's confusion-matrix-derived metrics,
    kept for audit/debugging even when it was not chosen."""

    model_config = ConfigDict(frozen=True)

    threshold: float
    predicted_positive: int
    precision: float | None
    recall: float | None
    objective_value: float | None


class ThresholdSelectionResult(BaseModel):
    """The chosen threshold, its objective value, and the full candidate
    sweep that produced it."""

    model_config = ConfigDict(frozen=True)

    threshold: float
    objective: Literal["max_f1", "youden_j", "recall_at_min_precision"]
    objective_value: float | None
    candidate_sweep: list[ThresholdCandidateResult]


def select_threshold(
    examples: list[ScoredExample], config: ThresholdConfig
) -> ThresholdSelectionResult:
    """Sweeps every candidate threshold and selects the one maximizing
    ``config.objective``.

    Raises ``ValueError`` if ``examples`` is empty.
    """
    if not examples:
        raise ValueError("select_threshold: examples is empty; nothing to select a threshold from")

    scores = [example.score for example in examples]
    labels = [example.is_positive for example in examples]
    total_positive = sum(1 for label in labels if label)
    total_negative = len(labels) - total_positive

    candidate_thresholds = sorted({0.0, 1.0, *scores})

    sweep: list[ThresholdCandidateResult] = []
    for threshold in candidate_thresholds:
        paired = list(zip(scores, labels, strict=True))
        true_positive = sum(1 for s, label in paired if s >= threshold and label)
        false_positive = sum(1 for s, label in paired if s >= threshold and not label)
        predicted_positive = true_positive + false_positive

        precision = true_positive / predicted_positive if predicted_positive > 0 else None
        recall = true_positive / total_positive if total_positive > 0 else None
        false_positive_rate = false_positive / total_negative if total_negative > 0 else None

        f1 = None
        if precision is not None and recall is not None and (precision + recall) > 0:
            f1 = 2 * precision * recall / (precision + recall)

        youden_j = None
        if recall is not None and false_positive_rate is not None:
            youden_j = recall - false_positive_rate

        objective_value: float | None
        if config.objective == "max_f1":
            objective_value = f1
        elif config.objective == "youden_j":
            objective_value = youden_j
        else:
            assert config.min_precision is not None  # enforced by ThresholdConfig's validator
            objective_value = (
                recall if precision is not None and precision >= config.min_precision else None
            )

        sweep.append(
            ThresholdCandidateResult(
                threshold=threshold,
                predicted_positive=predicted_positive,
                precision=precision,
                recall=recall,
                objective_value=objective_value,
            )
        )

    def _sort_key(candidate: ThresholdCandidateResult) -> tuple[float, float]:
        value = candidate.objective_value
        return (value if value is not None else float("-inf"), candidate.threshold)

    best = max(sweep, key=_sort_key)
    return ThresholdSelectionResult(
        threshold=best.threshold,
        objective=config.objective,
        objective_value=best.objective_value,
        candidate_sweep=sweep,
    )
