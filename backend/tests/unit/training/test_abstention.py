from typing import Any

from app.evaluation.metrics import CalibrationBin
from app.features.extraction import FeatureVector
from app.features.feature_set import DEFAULT_FEATURE_SET
from app.training.abstention import AbstentionReason, evaluate_abstention
from app.training.contract import AbstentionConfig
from app.training.preprocessing import FeatureStat, PreprocessingSpec
from tests.unit.evaluation.factories import make_feature_vector

_FEATURE_NAMES = DEFAULT_FEATURE_SET.feature_names


def _spec() -> PreprocessingSpec:
    stats = {
        name: FeatureStat(
            center=5.0,
            scale=1.0,
            is_constant=False,
            missing_fill_value=5.0,
            train_min=0.0,
            train_max=10.0,
            train_iqr=2.0,
        )
        for name in _FEATURE_NAMES
    }
    return PreprocessingSpec(
        feature_set_version=DEFAULT_FEATURE_SET.version, feature_order=_FEATURE_NAMES, stats=stats
    )


def _neutral_vector(**overrides: Any) -> FeatureVector:
    """A feature vector with every value at the fitted center (5.0) and no
    missingness -- deliberately in-distribution and far from any margin,
    so only the check under test can fire."""
    defaults: dict[str, Any] = {
        "values": dict.fromkeys(_FEATURE_NAMES, 5.0),
        "missingness": dict.fromkeys(_FEATURE_NAMES, False),
    }
    defaults.update(overrides)
    return make_feature_vector(**defaults)


def _full_bins(count: int) -> list[CalibrationBin]:
    return [
        CalibrationBin(
            bin_lower=i / 10,
            bin_upper=(i + 1) / 10,
            predicted_mean=0.5,
            observed_rate=0.5,
            count=count,
        )
        for i in range(10)
    ]


def test_no_check_fires_on_a_clean_in_distribution_case() -> None:
    vector = _neutral_vector()
    assessment = evaluate_abstention(
        score=0.9,
        threshold=0.5,
        calibration_bins=_full_bins(count=50),
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(),
    )
    assert assessment.should_abstain is False
    assert assessment.reasons == ()
    assert assessment.rationale is None


def test_schema_mismatch_short_circuits_every_other_check() -> None:
    mismatched = make_feature_vector(
        values={"unexpected_feature": 1.0}, missingness={"unexpected_feature": False}
    )
    assessment = evaluate_abstention(
        score=0.5,
        threshold=0.5,
        calibration_bins=None,
        feature_vector=mismatched,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(),
    )
    assert assessment.should_abstain is True
    assert assessment.reasons == (AbstentionReason.SCHEMA_MISMATCH,)


def test_missing_feature_fraction_triggers_insufficient_evidence() -> None:
    missingness = dict.fromkeys(_FEATURE_NAMES, True)
    vector = _neutral_vector(missingness=missingness)
    assessment = evaluate_abstention(
        score=0.9,
        threshold=0.5,
        calibration_bins=_full_bins(count=50),
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(max_missing_feature_fraction=0.4),
    )
    assert AbstentionReason.INSUFFICIENT_EVIDENCE in assessment.reasons
    assert assessment.should_abstain is True


def test_threshold_margin_check_fires_when_score_is_close_to_threshold() -> None:
    vector = _neutral_vector()
    assessment = evaluate_abstention(
        score=0.51,
        threshold=0.5,
        calibration_bins=_full_bins(count=50),
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(margin_epsilon=0.05),
    )
    assert assessment.reasons == (AbstentionReason.THRESHOLD_MARGIN,)


def test_calibration_bin_support_check_fires_on_a_sparse_bin() -> None:
    vector = _neutral_vector()
    sparse_bins = _full_bins(count=50)
    sparse_bins[9] = CalibrationBin(
        bin_lower=0.9, bin_upper=1.0, predicted_mean=0.95, observed_rate=1.0, count=1
    )
    assessment = evaluate_abstention(
        score=0.95,
        threshold=0.5,
        calibration_bins=sparse_bins,
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(min_calibration_bin_support=5),
    )
    assert AbstentionReason.CALIBRATION_BIN_SUPPORT in assessment.reasons


def test_calibration_bin_support_check_skipped_when_bins_absent() -> None:
    vector = _neutral_vector()
    assessment = evaluate_abstention(
        score=0.95,
        threshold=0.5,
        calibration_bins=None,
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(),
    )
    assert AbstentionReason.CALIBRATION_BIN_SUPPORT not in assessment.reasons


def test_out_of_distribution_check_fires_on_extreme_feature_value() -> None:
    name = _FEATURE_NAMES[0]
    values = dict.fromkeys(_FEATURE_NAMES, 5.0)
    values[name] = 10_000.0
    vector = _neutral_vector(values=values)
    assessment = evaluate_abstention(
        score=0.9,
        threshold=0.5,
        calibration_bins=_full_bins(count=50),
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(ood_iqr_multiplier=3.0),
    )
    assert AbstentionReason.OUT_OF_DISTRIBUTION in assessment.reasons


def test_union_of_reasons_never_first_match_wins() -> None:
    """Both the margin check and the missingness check fire at once --
    the assessment must report both, never suppress one in favor of the
    other."""
    vector = _neutral_vector(missingness=dict.fromkeys(_FEATURE_NAMES, True))
    assessment = evaluate_abstention(
        score=0.51,
        threshold=0.5,
        calibration_bins=_full_bins(count=50),
        feature_vector=vector,
        preprocessing_spec=_spec(),
        config=AbstentionConfig(margin_epsilon=0.05, max_missing_feature_fraction=0.4),
    )
    assert set(assessment.reasons) == {
        AbstentionReason.THRESHOLD_MARGIN,
        AbstentionReason.INSUFFICIENT_EVIDENCE,
    }
