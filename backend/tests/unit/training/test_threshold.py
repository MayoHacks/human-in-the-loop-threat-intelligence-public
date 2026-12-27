from uuid import uuid4

import pytest

from app.training.contract import ScoredExample, ThresholdConfig
from app.training.threshold import select_threshold


def _examples(scores_and_labels: list[tuple[float, bool]]) -> list[ScoredExample]:
    return [
        ScoredExample(scenario_id=uuid4(), score=score, is_positive=is_positive)
        for score, is_positive in scores_and_labels
    ]


def test_select_threshold_rejects_empty_examples() -> None:
    with pytest.raises(ValueError, match="empty"):
        select_threshold([], ThresholdConfig())


def test_tie_break_chooses_the_highest_threshold() -> None:
    """No negatives at all: thresholds 0.0 and 0.5 both predict both
    positives correctly (f1=1.0), a genuine tie. The pinned tie-break
    (ADR-0012) must choose the higher of the two, 0.5, not 0.0."""
    examples = _examples([(0.5, True), (0.9, True)])
    result = select_threshold(examples, ThresholdConfig(objective="max_f1"))
    assert result.threshold == 0.5
    assert result.objective_value == pytest.approx(1.0)


def test_candidate_sweep_includes_endpoints() -> None:
    examples = _examples([(0.3, False), (0.7, True)])
    result = select_threshold(examples, ThresholdConfig())
    thresholds = {c.threshold for c in result.candidate_sweep}
    assert 0.0 in thresholds
    assert 1.0 in thresholds


def test_youden_j_objective_selects_best_separating_threshold() -> None:
    examples = _examples(
        [(0.1, False), (0.2, False), (0.8, True), (0.9, True), (0.5, False), (0.6, True)]
    )
    result = select_threshold(examples, ThresholdConfig(objective="youden_j"))
    assert result.objective == "youden_j"
    assert result.objective_value is not None
    # Every candidate's objective_value in the sweep is <= the chosen one.
    defined_values = [
        c.objective_value for c in result.candidate_sweep if c.objective_value is not None
    ]
    assert result.objective_value == max(defined_values)


def test_recall_at_min_precision_only_selects_eligible_thresholds() -> None:
    # Only thresholds >= 0.8 achieve precision >= 0.9 (a clean high-score
    # region with zero negatives); every lower threshold mixes in enough
    # negatives to fall below the 0.9 precision floor and must be
    # ineligible for selection.
    examples = _examples(
        [(0.1, False), (0.2, False), (0.3, False), (0.8, True), (0.9, True)]
    )
    config = ThresholdConfig(objective="recall_at_min_precision", min_precision=0.9)
    result = select_threshold(examples, config)
    chosen = next(c for c in result.candidate_sweep if c.threshold == result.threshold)
    assert chosen.precision is not None
    assert chosen.precision >= 0.9


def test_deterministic_across_repeated_calls() -> None:
    examples = _examples([(0.2, False), (0.4, True), (0.6, False), (0.8, True)])
    config = ThresholdConfig(objective="max_f1")
    first = select_threshold(examples, config)
    second = select_threshold(examples, config)
    assert first == second
