from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.evaluation.cases import EvaluationCase
from app.evaluation.metrics import MetricsConfig, compute_metrics
from app.evaluation.predictor import PredictionOutcome, PredictionResult
from tests.unit.evaluation.factories import make_evaluation_case, make_prediction_result


def _fixture_rows() -> tuple[list[EvaluationCase], list[PredictionResult]]:
    """Six fixed rows: 1 TP, 1 FN, 1 FP, 2 TN, 1 abstained.

    Hand-computed expected values (``MetricsConfig()`` defaults):

      precision = TP / (TP + FP) = 1 / 2 = 0.5
      recall    = TP / (TP + FN) = 1 / 2 = 0.5
      f1        = 2 * 0.5 * 0.5 / (0.5 + 0.5) = 0.5
      accuracy  = (TP + TN) / (TP + FP + TN + FN) = 3 / 5 = 0.6

      brier_score, over the 5 non-abstained scored rows (target = 1.0 for a
      positive label, 0.0 for a negative label):
        A: label positive, score 0.9 -> (0.9 - 1) ** 2 = 0.01
        B: label positive, score 0.3 -> (0.3 - 1) ** 2 = 0.49
        C: label negative, score 0.7 -> (0.7 - 0) ** 2 = 0.49
        D: label negative, score 0.2 -> (0.2 - 0) ** 2 = 0.04
        E: label negative, score 0.4 -> (0.4 - 0) ** 2 = 0.16
        mean = (0.01 + 0.49 + 0.49 + 0.04 + 0.16) / 5 = 1.19 / 5 = 0.238

    PR-AUC / ROC-AUC / precision@K / recall@K / recall@FPR / calibration /
    selective risk (hand-derived against ``MetricsConfig()`` defaults --
    ``k_values=(5, 10)``, ``fixed_fpr_values=(0.1, 0.2)``,
    ``coverage_levels=(0.5, 0.75, 1.0)``, 10 equal-width calibration bins):

      ``scored_sorted`` (score desc, no ties): A(.9,+,TP) C(.7,-,FP)
      E(.4,-,TN) B(.3,+,FN) D(.2,-,TN) -- total_positive=2, total_negative=3.

      Cumulative curve points (fpr, tpr, precision, recall), one per
      distinct score, starting from the (0, 0, 1, 0) origin:
        after A (tp=1,fp=0): (0,     .5, 1,    .5)
        after C (tp=1,fp=1): (1/3,   .5, .5,   .5)
        after E (tp=1,fp=2): (2/3,   .5, 1/3,  .5)
        after B (tp=2,fp=2): (2/3,   1,  .5,   1)
        after D (tp=2,fp=3): (1,     1,  .4,   1)

      PR-AUC = trapezoidal area over (recall, precision) across the 6
      points above (origin + 5): 1/2 + 0 + 0 + 5/24 + 0 = 17/24 = 0.708333...
      ROC-AUC = trapezoidal area over (fpr, tpr): 0 + 1/6 + 1/6 + 0 + 1/3
        = 2/3 = 0.666667...

      precision@5 = 2 positives in top-5 (all 5 scored rows) / 5 = 0.4
      recall@5    = 2 positives in top-5 / 2 total positives = 1.0
      precision@10 = 2 / 10 (literal k, top-10 is still just the 5 rows) = 0.2
      recall@10    = 2 / 2 = 1.0

      recall@FPR<=0.1 = max tpr among curve points with fpr<=0.1: only the
        origin (fpr=0,tpr=0) and the post-A point (fpr=0,tpr=.5) qualify
        -> 0.5. recall@FPR<=0.2 = same eligible set -> 0.5.

      Calibration bins (index = min(int(score*10), 9)): D->bin2 (mean .2,
        observed 0.0), B->bin3 (mean .3, observed 1.0), E->bin4 (mean .4,
        observed 0.0), C->bin7 (mean .7, observed 0.0), A->bin9 (mean .9,
        observed 1.0); all other 5 bins empty.
        calibration_error = (|.2-0|+|.3-1|+|.4-0|+|.7-0|+|.9-1|) / 5
          = (.2+.7+.4+.7+.1) / 5 = 2.1 / 5 = 0.42

      Selective risk: ranked by |score-.5| descending: A(.4), D(.3), then
        C and B tied at .2 (order between them is broken by scenario_id,
        which is random per test run -- but both C and B are *incorrect*
        predictions [C is the FP, B is the FN], so which one sorts first
        never changes which values land in a given coverage subset's
        correct/incorrect counts), then E(.1).
        coverage=0.5 -> top ceil(.5*5)=3 = {A, D, one of B/C}: 2 correct
          (A, D) / 3 = risk 1/3 = 0.333333...
        coverage=0.75 -> top ceil(.75*5)=4 = {A, D, B, C}: 2 correct / 4
          = risk 0.5
        coverage=1.0 -> all 5: 3 correct (A, D, E) / 5 = risk 0.4
    """
    scenario_ids = [uuid4() for _ in range(6)]
    rows = [
        (scenario_ids[0], True, PredictionOutcome.POSITIVE, 0.9),  # A: TP
        (scenario_ids[1], True, PredictionOutcome.NEGATIVE, 0.3),  # B: FN
        (scenario_ids[2], False, PredictionOutcome.POSITIVE, 0.7),  # C: FP
        (scenario_ids[3], False, PredictionOutcome.NEGATIVE, 0.2),  # D: TN
        (scenario_ids[4], False, PredictionOutcome.NEGATIVE, 0.4),  # E: TN
        (scenario_ids[5], True, PredictionOutcome.ABSTAIN, None),  # F: abstain
    ]
    cases = [
        make_evaluation_case(scenario_id=sid, label_overrides={"is_positive": is_positive})
        for sid, is_positive, _outcome, _score in rows
    ]
    predictions = [
        make_prediction_result(scenario_id=sid, outcome=outcome, score=score)
        for sid, _is_positive, outcome, score in rows
    ]
    return cases, predictions


def test_compute_metrics_pinned_worked_example() -> None:
    cases, predictions = _fixture_rows()
    report = compute_metrics(cases, predictions, MetricsConfig())

    assert report.count == 6
    assert report.positive_count == 3
    assert report.negative_count == 3
    assert report.abstained_count == 1

    cm = report.confusion_matrix
    assert cm.true_positive == 1
    assert cm.false_positive == 1
    assert cm.true_negative == 2
    assert cm.false_negative == 1
    assert cm.abstained == 1

    assert report.precision.value == pytest.approx(0.5)
    assert report.recall.value == pytest.approx(0.5)
    assert report.f1.value == pytest.approx(0.5)
    assert report.accuracy.value == pytest.approx(0.6)
    assert report.brier_score.value == pytest.approx(0.238)

    assert report.pr_auc.value == pytest.approx(17 / 24)
    assert report.roc_auc.value == pytest.approx(2 / 3)

    assert report.precision_at_k[5].value == pytest.approx(0.4)
    assert report.recall_at_k[5].value == pytest.approx(1.0)
    assert report.precision_at_k[10].value == pytest.approx(0.2)
    assert report.recall_at_k[10].value == pytest.approx(1.0)

    assert report.recall_at_fixed_fpr[0.1].value == pytest.approx(0.5)
    assert report.recall_at_fixed_fpr[0.2].value == pytest.approx(0.5)

    assert report.selective_risk_at_coverage[0.5].value == pytest.approx(1 / 3)
    assert report.selective_risk_at_coverage[0.75].value == pytest.approx(0.5)
    assert report.selective_risk_at_coverage[1.0].value == pytest.approx(0.4)

    assert report.calibration_error.value == pytest.approx(0.42)
    assert len(report.calibration_bins) == 10
    expected_bins = {
        2: (0.2, 0.0, 1),  # D
        3: (0.3, 1.0, 1),  # B
        4: (0.4, 0.0, 1),  # E
        7: (0.7, 0.0, 1),  # C
        9: (0.9, 1.0, 1),  # A
    }
    for index, calibration_bin in enumerate(report.calibration_bins):
        assert calibration_bin.bin_lower == pytest.approx(index / 10)
        assert calibration_bin.bin_upper == pytest.approx((index + 1) / 10)
        if index in expected_bins:
            expected_mean, expected_observed, expected_count = expected_bins[index]
            assert calibration_bin.count == expected_count
            assert calibration_bin.predicted_mean == pytest.approx(expected_mean)
            assert calibration_bin.observed_rate == pytest.approx(expected_observed)
        else:
            assert calibration_bin.count == 0
            assert calibration_bin.predicted_mean is None
            assert calibration_bin.observed_rate is None


def test_compute_metrics_zero_positives_leaves_recall_undefined() -> None:
    scenario_ids = [uuid4() for _ in range(3)]
    cases = [
        make_evaluation_case(scenario_id=sid, label_overrides={"is_positive": False})
        for sid in scenario_ids
    ]
    predictions = [
        make_prediction_result(scenario_id=sid, outcome=PredictionOutcome.NEGATIVE, score=0.1)
        for sid in scenario_ids
    ]
    report = compute_metrics(cases, predictions, MetricsConfig())
    assert report.recall.value is None
    assert report.recall.undefined_reason


def test_compute_metrics_fully_abstained_dataset() -> None:
    scenario_ids = [uuid4() for _ in range(4)]
    cases = [
        make_evaluation_case(scenario_id=sid, label_overrides={"is_positive": i % 2 == 0})
        for i, sid in enumerate(scenario_ids)
    ]
    predictions = [
        make_prediction_result(scenario_id=sid, outcome=PredictionOutcome.ABSTAIN, score=None)
        for sid in scenario_ids
    ]
    report = compute_metrics(cases, predictions, MetricsConfig())
    assert report.accuracy.value is None
    assert report.abstention_coverage.value == 0.0


def test_compute_metrics_empty_input_does_not_raise() -> None:
    report = compute_metrics([], [], MetricsConfig())

    assert report.count == 0
    assert report.precision.value is None and report.precision.undefined_reason
    assert report.recall.value is None and report.recall.undefined_reason
    assert report.f1.value is None and report.f1.undefined_reason
    assert report.accuracy.value is None and report.accuracy.undefined_reason
    assert report.pr_auc.value is None and report.pr_auc.undefined_reason
    assert report.roc_auc.value is None and report.roc_auc.undefined_reason
    assert report.brier_score.value is None and report.brier_score.undefined_reason
    assert report.calibration_error.value is None and report.calibration_error.undefined_reason
    assert (
        report.abstention_coverage.value is None and report.abstention_coverage.undefined_reason
    )


def test_compute_metrics_raises_for_unmatched_scenario_id() -> None:
    case = make_evaluation_case(scenario_id=uuid4())
    other_prediction = make_prediction_result(scenario_id=uuid4())
    with pytest.raises(ValueError):
        compute_metrics([case], [other_prediction], MetricsConfig())


def test_metrics_config_rejects_zero_calibration_bin_count() -> None:
    with pytest.raises(ValidationError):
        MetricsConfig(calibration_bin_count=0)
