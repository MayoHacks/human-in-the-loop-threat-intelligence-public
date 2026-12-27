from datetime import UTC, datetime

import pytest

from app.evaluation.baseline import RuleBasedPredictorAdapter
from app.evaluation.benchmark import (
    BenchmarkRunner,
    DatasetChecksumMismatchError,
    DatasetGeneratorVersionMismatchError,
)
from app.evaluation.metrics import MetricsConfig
from app.evaluation.predictor import PredictionOutcome
from app.labeling import registry as label_registry
from app.labeling.label_set import DEFAULT_LABEL_DEFINITION, LabelDefinition
from app.schemas.enums import SignalLevel
from app.scoring.rules import RuleBasedRiskModel
from tests.unit.evaluation.factories import make_empty_manifest, make_manifest
from tests.unit.evaluation.fakes import AbstainingPredictor

SAMPLE_TIME = datetime(2025, 6, 1, tzinfo=UTC)


def test_run_raises_generator_version_mismatch_for_stale_generator_version() -> None:
    manifest = make_manifest(seed=1, scenario_count=100)
    bad_manifest = manifest.model_copy(
        update={"generator_version": "not-a-real-version", "checksum": "deliberately-wrong"}
    )
    runner = BenchmarkRunner()
    with pytest.raises(DatasetGeneratorVersionMismatchError):
        runner.run(
            bad_manifest,
            RuleBasedPredictorAdapter(RuleBasedRiskModel()),
            metrics_config=MetricsConfig(),
            computed_at=SAMPLE_TIME,
        )


def test_run_raises_base_checksum_mismatch_for_tampered_checksum() -> None:
    manifest = make_manifest(seed=2, scenario_count=100)
    tampered_manifest = manifest.model_copy(update={"checksum": "deliberately-wrong"})
    runner = BenchmarkRunner()
    with pytest.raises(DatasetChecksumMismatchError) as exc_info:
        runner.run(
            tampered_manifest,
            RuleBasedPredictorAdapter(RuleBasedRiskModel()),
            metrics_config=MetricsConfig(),
            computed_at=SAMPLE_TIME,
        )
    # Must be the base error, not the generator-version-mismatch subclass:
    # generator_version matches here, so the mismatch is unexplained (tampering).
    assert type(exc_info.value) is DatasetChecksumMismatchError


def test_run_raises_value_error_for_zero_scenario_manifest() -> None:
    manifest = make_empty_manifest()
    runner = BenchmarkRunner()
    with pytest.raises(ValueError):
        runner.run(
            manifest,
            RuleBasedPredictorAdapter(RuleBasedRiskModel()),
            metrics_config=MetricsConfig(),
            computed_at=SAMPLE_TIME,
        )


def test_run_with_fully_abstaining_predictor_reflects_full_abstention() -> None:
    manifest = make_manifest(seed=3, scenario_count=200)
    runner = BenchmarkRunner()
    result = runner.run(
        manifest,
        AbstainingPredictor(),
        metrics_config=MetricsConfig(),
        computed_at=SAMPLE_TIME,
    )

    assert result.status == "completed"
    assert all(p.outcome is PredictionOutcome.ABSTAIN for p in result.predictions)

    test_metrics = result.test_metrics
    assert test_metrics.count > 0
    assert test_metrics.abstained_count == test_metrics.count
    assert test_metrics.abstention_coverage.value == 0.0
    assert test_metrics.accuracy.value is None
    assert test_metrics.accuracy.undefined_reason
    assert test_metrics.confusion_matrix.true_positive == 0
    assert test_metrics.confusion_matrix.false_positive == 0
    assert test_metrics.confusion_matrix.true_negative == 0
    assert test_metrics.confusion_matrix.false_negative == 0
    assert test_metrics.confusion_matrix.abstained == test_metrics.count


def test_run_single_class_test_split_leaves_pr_auc_and_roc_auc_undefined(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Registers a temporary label definition under which every non-excluded
    scenario is positive, so the TEST split's non-abstained population has
    zero negative examples -- exercising ``compute_metrics``'s single-class
    handling end-to-end via ``BenchmarkRunner``, not just in isolation."""
    all_positive_label_definition = LabelDefinition(
        version="labeldef-test-all-positive",
        positive_signal_levels=frozenset({SignalLevel.LOW, SignalLevel.MEDIUM, SignalLevel.HIGH}),
        severity_map=DEFAULT_LABEL_DEFINITION.severity_map,
        ambiguous_policy="exclude",
    )
    manifest = make_manifest(
        seed=4, scenario_count=200, label_definition=all_positive_label_definition
    )
    monkeypatch.setitem(
        label_registry._KNOWN_LABEL_DEFINITIONS,
        all_positive_label_definition.version,
        all_positive_label_definition,
    )

    runner = BenchmarkRunner()
    result = runner.run(
        manifest,
        RuleBasedPredictorAdapter(RuleBasedRiskModel()),
        metrics_config=MetricsConfig(),
        computed_at=SAMPLE_TIME,
    )

    assert result.test_metrics.positive_count > 0
    assert result.test_metrics.negative_count == 0
    assert result.test_metrics.pr_auc.value is None
    assert result.test_metrics.pr_auc.undefined_reason
    assert result.test_metrics.roc_auc.value is None
    assert result.test_metrics.roc_auc.undefined_reason
