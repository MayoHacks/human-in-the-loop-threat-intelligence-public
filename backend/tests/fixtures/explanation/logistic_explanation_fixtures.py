"""Hand-pinned logistic-regression explanation fixture (ADR-0013, Task
5A-4A, plan section H's "Independent hand-pinning discipline" -- resolves a
test-auditor finding, Task 5A-4A gate-resolution re-review, 2026-07-30).

A small, fixed, two-feature ``PreprocessingSpec`` with fixed ``stats``,
fixed ``coef``/``intercept``, one uncalibrated and one sigmoid-calibrated
variant, and one fixed ``FeatureVector``, together with **by-hand-worked**
expected values -- computed independently, with a plain calculator-style
script using only ``math.exp``, never by calling
``TrainedModelPredictorAdapter.explain``/``app.explanation.logistic_explainer
.compute_explanation`` themselves. Checked into Git. See
``backend/tests/unit/explanation/test_logistic_explainer_hand_pinned.py``
for the assertions against this fixture's real output.

**Hand computation (shown for reviewer verification):**

``feature_a``: raw value ``4.0``, ``center=0.0``, ``scale=2.0`` ->
preprocessed ``(4.0 - 0.0) / 2.0 = 2.0``.
``feature_b``: raw value ``2.0``, ``center=1.0``, ``scale=0.5`` ->
preprocessed ``(2.0 - 1.0) / 0.5 = 2.0``.

Coefficients: ``feature_a`` -> ``0.5``, ``feature_b`` -> ``-1.0``.
Intercept: ``0.2``.

Contributions: ``feature_a`` -> ``0.5 * 2.0 = 1.0``; ``feature_b`` ->
``-1.0 * 2.0 = -2.0``.

Logit: ``0.2 + 1.0 + (-2.0) = -0.8``.

Raw (uncalibrated) probability: ``sigmoid(-0.8) = 1 / (1 + e^0.8) =
0.31002551887238755`` (computed to 17 significant digits via
``1 / (1 + math.exp(0.8))``).

Calibrated probability (second, calibrated fixture variant only), fixed
sigmoid-calibration params ``a=1.5``, ``b=-0.1``:
``sigmoid(1.5 * 0.31002551887238755 + (-0.1)) = sigmoid(0.36503827830858133)
= 0.5902595096943891``.
"""

from datetime import UTC, datetime
from uuid import UUID

from app.evaluation.predictor import PredictorInput
from app.features.extraction import FeatureVector
from app.schemas.enums import EventCategory
from app.schemas.provenance import Provenance
from app.schemas.records import ObservedEvent
from app.training.calibration import SigmoidCalibrationParams
from app.training.contract import AbstentionConfig
from app.training.predictor_adapter import TrainedLogisticRegressionModel
from app.training.preprocessing import FeatureStat, PreprocessingSpec

FIXTURE_FEATURE_SET_VERSION = "logistic-explanation-fixture-v1"
FIXTURE_SCENARIO_ID = UUID("b0000000-0000-4000-8000-000000000001")
FIXTURE_ASSESSMENT_ID = UUID("b0000000-0000-4000-8000-000000000002")
FIXTURE_TIME = datetime(2026, 1, 1, tzinfo=UTC)

FEATURE_A_RAW = 4.0
FEATURE_B_RAW = 2.0

# By-hand-worked expected values -- see module docstring.
EXPECTED_FEATURE_A_PREPROCESSED = 2.0
EXPECTED_FEATURE_B_PREPROCESSED = 2.0
EXPECTED_CONTRIBUTION_A = 1.0
EXPECTED_CONTRIBUTION_B = -2.0
EXPECTED_LOGIT = -0.8
EXPECTED_RAW_PROBABILITY = 0.31002551887238755
EXPECTED_CALIBRATION_A = 1.5
EXPECTED_CALIBRATION_B = -0.1
EXPECTED_CALIBRATED_PROBABILITY = 0.5902595096943891

_LENIENT_ABSTENTION_CONFIG = AbstentionConfig(
    margin_epsilon=0.0,
    min_calibration_bin_support=0,
    max_missing_feature_fraction=1.0,
    ood_iqr_multiplier=1000.0,
)


def _fixture_preprocessing_spec() -> PreprocessingSpec:
    return PreprocessingSpec(
        feature_set_version=FIXTURE_FEATURE_SET_VERSION,
        feature_order=("feature_a", "feature_b"),
        stats={
            "feature_a": FeatureStat(
                center=0.0,
                scale=2.0,
                is_constant=False,
                missing_fill_value=0.0,
                train_min=-10.0,
                train_max=10.0,
                train_iqr=5.0,
            ),
            "feature_b": FeatureStat(
                center=1.0,
                scale=0.5,
                is_constant=False,
                missing_fill_value=1.0,
                train_min=-5.0,
                train_max=5.0,
                train_iqr=2.0,
            ),
        },
    )


def build_uncalibrated_model() -> TrainedLogisticRegressionModel:
    """The fixed fixture model, no calibration fitted."""
    return TrainedLogisticRegressionModel(
        coef=(0.5, -1.0),
        intercept=0.2,
        preprocessing=_fixture_preprocessing_spec(),
        calibration=None,
        calibration_bins=None,
        threshold=0.5,
        abstention_config=_LENIENT_ABSTENTION_CONFIG,
        algorithm_version="logistic-explanation-fixture-model-v1",
        decision_policy_version="logistic-explanation-fixture-policy-v1",
    )


def build_calibrated_model() -> TrainedLogisticRegressionModel:
    """The identical fixed fixture model, with fixed sigmoid calibration
    params (``a=1.5``, ``b=-0.1``) -- never refit, applied verbatim."""
    return TrainedLogisticRegressionModel(
        coef=(0.5, -1.0),
        intercept=0.2,
        preprocessing=_fixture_preprocessing_spec(),
        calibration=SigmoidCalibrationParams(
            a=EXPECTED_CALIBRATION_A, b=EXPECTED_CALIBRATION_B
        ),
        calibration_bins=None,
        threshold=0.5,
        abstention_config=_LENIENT_ABSTENTION_CONFIG,
        algorithm_version="logistic-explanation-fixture-model-v1",
        decision_policy_version="logistic-explanation-fixture-policy-v1",
    )


def build_fixture_predictor_input() -> PredictorInput:
    provenance = Provenance(
        source_system="logistic-explanation-fixture",
        source_id="fixture-1",
        retrieved_or_ingested_at=FIXTURE_TIME,
    )
    event = ObservedEvent(
        category=EventCategory.FORCE_PROTECTION_ANOMALY,
        occurred_at=FIXTURE_TIME,
        observed_at=FIXTURE_TIME,
        summary="Fixture event for the logistic-explanation hand-pinned fixture.",
        provenance=provenance,
    )
    features = FeatureVector(
        scenario_id=FIXTURE_SCENARIO_ID,
        feature_set_version=FIXTURE_FEATURE_SET_VERSION,
        values={"feature_a": FEATURE_A_RAW, "feature_b": FEATURE_B_RAW},
        missingness={"feature_a": False, "feature_b": False},
        source_assessment_id=FIXTURE_ASSESSMENT_ID,
        source_model_version="fixture-source-model-v1",
    )
    return PredictorInput(
        scenario_id=FIXTURE_SCENARIO_ID,
        generated_at=FIXTURE_TIME,
        event=event,
        evidence=[],
        entities=[],
        features=features,
    )
