from uuid import uuid4

from app.training.calibration import apply_calibration, fit_calibration
from app.training.contract import CalibrationConfig, ScoredExample


def _examples(scores_and_labels: list[tuple[float, bool]]) -> list[ScoredExample]:
    return [
        ScoredExample(scenario_id=uuid4(), score=score, is_positive=is_positive)
        for score, is_positive in scores_and_labels
    ]


def test_insufficient_support_falls_back_to_no_calibration() -> None:
    # 6 samples total, well below every configured minimum.
    examples = _examples(
        [(0.2, False), (0.3, False), (0.4, True), (0.6, True), (0.7, False), (0.9, True)]
    )
    config = CalibrationConfig()

    report, params, warnings = fit_calibration(examples, config)

    assert report.gate_passed is False
    assert report.method == "none"
    assert params is None
    assert report.brier_after is None
    assert report.ece_after is None
    assert report.calibration_bins_after is None
    assert len(warnings) == 1
    assert warnings[0].code == "calibration_insufficient_support"


def test_insufficient_support_never_forces_a_fit() -> None:
    """Never silently forces a calibrated model when support is
    insufficient -- the raw score must pass through unchanged."""
    examples = _examples([(0.2, False), (0.8, True), (0.5, False)])
    report, params, _warnings = fit_calibration(examples, CalibrationConfig())
    assert params is None
    assert apply_calibration(0.42, params) == 0.42


def test_sufficient_support_fits_sigmoid_calibration() -> None:
    config = CalibrationConfig(
        min_total_samples=20, min_positive_count=5, min_negative_count=5, min_scenario_count=20
    )
    scores_and_labels = []
    for i in range(15):
        scores_and_labels.append((0.1 + 0.01 * i, False))
    for i in range(15):
        scores_and_labels.append((0.6 + 0.01 * i, True))
    examples = _examples(scores_and_labels)

    report, params, warnings = fit_calibration(examples, config)

    assert report.gate_passed is True
    assert report.method == "sigmoid"
    assert params is not None
    assert report.brier_after is not None
    assert report.calibration_bins_after is not None
    assert len(report.calibration_bins_after) == 10
    assert warnings == []


def test_apply_calibration_is_identity_without_params() -> None:
    assert apply_calibration(0.37, None) == 0.37


def test_apply_calibration_maps_into_unit_interval() -> None:
    from app.training.calibration import SigmoidCalibrationParams

    params = SigmoidCalibrationParams(a=2.0, b=-1.0)
    calibrated = apply_calibration(0.8, params)
    assert 0.0 <= calibrated <= 1.0
