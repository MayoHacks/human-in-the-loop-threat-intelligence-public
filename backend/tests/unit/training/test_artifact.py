from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.evaluation.metrics import CalibrationBin
from app.training.artifact import (
    ARTIFACT_SCHEMA_NAME,
    ARTIFACT_SCHEMA_VERSION,
    ArtifactDecodeError,
    ArtifactSchemaValidationError,
    ArtifactSerializationError,
    build_artifact_payload,
    build_dependency_metadata,
    decode_and_parse_canonical_json,
    serialize_artifact_payload,
    validate_artifact_schema,
)
from app.training.calibration import SigmoidCalibrationParams
from app.training.contract import AbstentionConfig, AlgorithmId
from app.training.preprocessing import FeatureStat, PreprocessingSpec

_FEATURE_NAMES = ("evidence_count", "entity_count")


def _preprocessing_spec() -> PreprocessingSpec:
    stats = {
        name: FeatureStat(
            center=0.0,
            scale=1.0,
            is_constant=False,
            missing_fill_value=0.0,
            train_min=-10.0,
            train_max=10.0,
            train_iqr=2.0,
        )
        for name in _FEATURE_NAMES
    }
    return PreprocessingSpec(
        feature_set_version="featureset-2026.1", feature_order=_FEATURE_NAMES, stats=stats
    )


def _dependency_metadata() -> dict[str, str]:
    return build_dependency_metadata(python="3.12.13", numpy="2.1.0", scikit_learn="1.5.2")


def _calibration_bins() -> list[CalibrationBin]:
    """Two contiguous, sorted bins spanning exactly ``[0, 1]`` -- the same
    shape ``app.training.calibration.fit_calibration`` produces (there,
    always ``_BIN_COUNT = 10`` bins; two is enough here to exercise
    contiguity/ordering without hardcoding that constant)."""
    return [
        CalibrationBin(
            bin_lower=0.0, bin_upper=0.5, predicted_mean=0.2, observed_rate=0.1, count=2
        ),
        CalibrationBin(
            bin_lower=0.5, bin_upper=1.0, predicted_mean=0.8, observed_rate=0.75, count=20
        ),
    ]


def _payload(**overrides: object) -> dict[str, object]:
    defaults: dict[str, object] = dict(
        model_id=uuid4(),
        training_run_id=uuid4(),
        algorithm_id=AlgorithmId.LOGISTIC_REGRESSION,
        model_version="logreg-2026.1",
        feature_set_version="featureset-2026.1",
        label_definition_version="labels-2026.1",
        preprocessing=_preprocessing_spec(),
        coef=(0.5, -0.25),
        intercept=0.1,
        calibration=SigmoidCalibrationParams(a=1.0, b=0.0),
        calibration_bins=_calibration_bins(),
        threshold=0.5,
        threshold_objective="max_f1",
        abstention_config=AbstentionConfig(),
        dependency_metadata=_dependency_metadata(),
    )
    defaults.update(overrides)
    return build_artifact_payload(**defaults)  # type: ignore[arg-type]


def test_build_artifact_payload_has_expected_top_level_shape() -> None:
    payload = _payload()
    assert payload["artifact_schema"] == ARTIFACT_SCHEMA_NAME
    assert payload["artifact_schema_version"] == ARTIFACT_SCHEMA_VERSION
    assert payload["algorithm_id"] == "logistic_regression"
    assert set(payload) == {
        "artifact_schema",
        "artifact_schema_version",
        "algorithm_id",
        "model_id",
        "model_version",
        "training_run_id",
        "feature_set_version",
        "label_definition_version",
        "ordered_feature_schema",
        "dependency_metadata",
        "model_parameters",
        "preprocessing",
        "calibration",
        "calibration_bins",
        "threshold_policy",
        "abstention_policy",
    }


def test_ordered_feature_schema_matches_preprocessing_spec_order() -> None:
    payload = _payload()
    assert payload["ordered_feature_schema"] == list(_FEATURE_NAMES)


def test_model_parameters_carries_coefficients_and_intercept() -> None:
    payload = _payload()
    assert payload["model_parameters"] == {"coefficients": [0.5, -0.25], "intercept": 0.1}


def test_threshold_policy_carries_threshold_and_objective() -> None:
    payload = _payload()
    assert payload["threshold_policy"] == {"threshold": 0.5, "objective": "max_f1"}


def test_dependency_metadata_is_allowlisted_to_three_keys() -> None:
    payload = _payload()
    dependency_metadata = payload["dependency_metadata"]
    assert isinstance(dependency_metadata, dict)
    assert set(dependency_metadata) == {"python", "numpy", "scikit_learn"}


def test_calibration_none_serializes_to_null() -> None:
    payload = _payload(calibration=None, calibration_bins=None)
    assert payload["calibration"] is None
    assert payload["calibration_bins"] is None


def test_calibration_present_serializes_method_and_params() -> None:
    payload = _payload(calibration=SigmoidCalibrationParams(a=2.0, b=-1.5))
    assert payload["calibration"] == {"method": "sigmoid", "a": 2.0, "b": -1.5}


def test_calibration_bins_serialize_verbatim_in_order() -> None:
    bins = _calibration_bins()
    payload = _payload(calibration_bins=bins)
    assert payload["calibration_bins"] == [b.model_dump(mode="json") for b in bins]


# --- calibration_bins: schema-level validation ------------------------------


def test_validate_artifact_schema_accepts_calibrated_payload_with_bins() -> None:
    payload = _payload()
    validated = validate_artifact_schema(payload)
    assert validated.calibration_bins is not None
    assert len(validated.calibration_bins) == 2
    assert validated.calibration_bins[0].bin_lower == 0.0
    assert validated.calibration_bins[-1].bin_upper == 1.0


def test_validate_artifact_schema_accepts_uncalibrated_fallback_with_null_bins() -> None:
    """The approved uncalibrated-fallback representation: both ``calibration``
    and ``calibration_bins`` null together."""
    payload = _payload(calibration=None, calibration_bins=None)
    validated = validate_artifact_schema(payload)
    assert validated.calibration is None
    assert validated.calibration_bins is None


def test_validate_artifact_schema_rejects_calibration_bins_without_calibration() -> None:
    """Bins present but no calibration params: an inconsistent artifact --
    the registered model would claim calibrated support with nothing to
    calibrate."""
    payload = _payload(calibration=None)
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_calibration_without_bins() -> None:
    """Calibration params present but no bins: rejects the case where the
    registered model claims calibrated support but its bin data is missing."""
    payload = _payload(calibration_bins=None)
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_empty_calibration_bins_list() -> None:
    payload = _payload()
    payload["calibration_bins"] = []
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_bins_not_starting_at_zero() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["bin_lower"] = 0.1  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_bins_not_ending_at_one() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[-1]["bin_upper"] = 0.9  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_gap_between_bins() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["bin_upper"] = 0.4  # type: ignore[index]  # leaves a [0.4, 0.5) gap
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_overlapping_bins() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["bin_upper"] = 0.6  # type: ignore[index]  # overlaps bins[1]'s [0.5, 1.0)
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_negative_count() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["count"] = -1  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_out_of_range_predicted_mean() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["predicted_mean"] = 1.5  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_out_of_range_observed_rate() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["observed_rate"] = -0.1  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_non_finite_bin_values() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["predicted_mean"] = float("nan")  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_zero_count_bin_with_a_mean() -> None:
    """A malformed record: count says "no members" but a mean is present."""
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["count"] = 0  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_positive_count_bin_missing_a_mean() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["predicted_mean"] = None  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_unexpected_field_inside_a_bin() -> None:
    payload = _payload()
    bins = payload["calibration_bins"]
    bins[0]["trusted"] = True  # type: ignore[index]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_zero_count_bin_with_null_means_is_a_valid_record() -> None:
    """A genuinely empty bin (no members) is valid on its own -- only the
    *inconsistent* combination (zero count with a non-null mean, or
    positive count with a null mean) is rejected."""
    zero_bin = CalibrationBin(
        bin_lower=0.0, bin_upper=0.5, predicted_mean=None, observed_rate=None, count=0
    )
    non_zero_bin = CalibrationBin(
        bin_lower=0.5, bin_upper=1.0, predicted_mean=0.5, observed_rate=0.5, count=1
    )
    payload = _payload(calibration_bins=[zero_bin, non_zero_bin])
    validated = validate_artifact_schema(payload)
    assert validated.calibration_bins is not None
    assert validated.calibration_bins[0].count == 0


def test_calibration_bin_rejects_bin_upper_not_greater_than_bin_lower() -> None:
    with pytest.raises(ValidationError):
        CalibrationBin(
            bin_lower=0.5, bin_upper=0.5, predicted_mean=None, observed_rate=None, count=0
        )


# --- serialization / checksum determinism -----------------------------------


def test_serialize_artifact_payload_is_deterministic() -> None:
    payload = _payload()
    first = serialize_artifact_payload(payload)
    second = serialize_artifact_payload(payload)
    assert first == second


def test_serialize_artifact_payload_uses_sorted_keys_and_compact_separators() -> None:
    payload = {"b": 1, "a": 2}
    serialized = serialize_artifact_payload(payload)
    assert serialized == b'{"a":2,"b":1}'


def test_serialize_artifact_payload_returns_utf8_bytes() -> None:
    serialized = serialize_artifact_payload(_payload())
    assert isinstance(serialized, bytes)
    # Round-trips cleanly as UTF-8 (would raise UnicodeDecodeError otherwise).
    serialized.decode("utf-8")


def test_identical_payloads_with_calibration_bins_produce_identical_checksums() -> None:
    import hashlib

    fixed_model_id = uuid4()
    fixed_training_run_id = uuid4()

    first = serialize_artifact_payload(
        _payload(model_id=fixed_model_id, training_run_id=fixed_training_run_id)
    )
    second = serialize_artifact_payload(
        _payload(model_id=fixed_model_id, training_run_id=fixed_training_run_id)
    )

    assert first == second
    assert hashlib.sha256(first).hexdigest() == hashlib.sha256(second).hexdigest()


def test_changing_calibration_bin_content_changes_the_checksum() -> None:
    import hashlib

    baseline = serialize_artifact_payload(_payload())
    baseline_checksum = hashlib.sha256(baseline).hexdigest()

    changed_bins = _calibration_bins()
    changed_bins[1] = CalibrationBin(
        bin_lower=0.5, bin_upper=1.0, predicted_mean=0.9, observed_rate=0.75, count=20
    )
    changed = serialize_artifact_payload(_payload(calibration_bins=changed_bins))
    changed_checksum = hashlib.sha256(changed).hexdigest()

    assert baseline != changed
    assert baseline_checksum != changed_checksum


def test_serialize_artifact_payload_rejects_nan() -> None:
    with pytest.raises(ArtifactSerializationError):
        serialize_artifact_payload({"value": float("nan")})


def test_serialize_artifact_payload_rejects_infinity() -> None:
    with pytest.raises(ArtifactSerializationError):
        serialize_artifact_payload({"value": float("inf")})
    with pytest.raises(ArtifactSerializationError):
        serialize_artifact_payload({"value": float("-inf")})


def test_serialize_artifact_payload_never_imports_pickle_or_joblib() -> None:
    import ast
    import inspect

    import app.training.artifact as artifact_module

    tree = ast.parse(inspect.getsource(artifact_module))
    imported_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_names.add(node.module.split(".")[0])
    assert "pickle" not in imported_names
    assert "joblib" not in imported_names
    assert "cloudpickle" not in imported_names


def test_decode_and_parse_round_trips_a_serialized_payload() -> None:
    payload = _payload()
    raw = serialize_artifact_payload(payload)
    decoded = decode_and_parse_canonical_json(raw)
    assert decoded == payload


def test_decode_and_parse_round_trips_the_uncalibrated_fallback() -> None:
    payload = _payload(calibration=None, calibration_bins=None)
    raw = serialize_artifact_payload(payload)
    decoded = decode_and_parse_canonical_json(raw)
    assert decoded == payload
    validated = validate_artifact_schema(decoded)
    assert validated.calibration is None
    assert validated.calibration_bins is None


def test_decode_rejects_invalid_utf8() -> None:
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b"\xff\xfe\x00")


def test_decode_rejects_malformed_json() -> None:
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b"{not: valid json}")


def test_decode_rejects_non_finite_json_tokens() -> None:
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b'{"value": NaN}')
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b'{"value": Infinity}')
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b'{"value": -Infinity}')


def test_decode_rejects_non_object_top_level_value() -> None:
    with pytest.raises(ArtifactDecodeError):
        decode_and_parse_canonical_json(b"[1, 2, 3]")


def test_validate_artifact_schema_accepts_a_well_formed_payload() -> None:
    payload = _payload()
    validated = validate_artifact_schema(payload)
    assert validated.algorithm_id == "logistic_regression"
    assert str(validated.model_id) == payload["model_id"]


def test_validate_artifact_schema_rejects_unknown_top_level_field() -> None:
    payload = _payload()
    payload["unexpected_field"] = "malicious"
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_unknown_nested_field() -> None:
    payload = _payload()
    payload["model_parameters"] = {**payload["model_parameters"], "trusted": True}  # type: ignore[dict-item]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_missing_required_field() -> None:
    payload = _payload()
    del payload["threshold_policy"]
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_unknown_algorithm_identifier() -> None:
    payload = _payload()
    payload["algorithm_id"] = "random_forest"
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_unknown_schema_version() -> None:
    payload = _payload()
    payload["artifact_schema_version"] = "99.9"
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)


def test_validate_artifact_schema_rejects_executable_style_extra_field() -> None:
    payload = _payload()
    payload["__reduce__"] = "os.system('echo pwned')"
    with pytest.raises(ArtifactSchemaValidationError):
        validate_artifact_schema(payload)
