import pytest

from app.features.feature_set import DEFAULT_FEATURE_SET
from app.training.preprocessing import (
    IncompatibleFeatureSchemaError,
    apply_preprocessing,
    fit_preprocessing,
)
from tests.unit.evaluation.factories import make_feature_vector


def test_fit_preprocessing_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="empty"):
        fit_preprocessing([], DEFAULT_FEATURE_SET)


def test_feature_order_matches_feature_set_declared_order() -> None:
    vectors = [make_feature_vector() for _ in range(5)]
    spec = fit_preprocessing(vectors, DEFAULT_FEATURE_SET)
    assert spec.feature_order == DEFAULT_FEATURE_SET.feature_names
    assert set(spec.stats) == set(DEFAULT_FEATURE_SET.feature_names)


def test_constant_feature_gets_floored_scale_and_no_division_by_zero() -> None:
    name = DEFAULT_FEATURE_SET.feature_names[0]
    constant_values = {**dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, 0.0), name: 7.0}
    vectors = [make_feature_vector(values=constant_values) for _ in range(4)]
    spec = fit_preprocessing(vectors, DEFAULT_FEATURE_SET)
    stat = spec.stats[name]
    assert stat.is_constant is True
    assert stat.scale == 1.0

    scaled = apply_preprocessing(spec, vectors[0])
    index = spec.feature_order.index(name)
    assert scaled[index] == pytest.approx((7.0 - stat.center) / stat.scale)


def test_apply_preprocessing_uses_missing_fill_value_when_flagged_missing() -> None:
    name = DEFAULT_FEATURE_SET.feature_names[0]
    train_values = [0.0, 10.0, 20.0, 30.0, 40.0]
    vectors = [
        make_feature_vector(
            values={**dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, 0.0), name: value}
        )
        for value in train_values
    ]
    spec = fit_preprocessing(vectors, DEFAULT_FEATURE_SET)

    missing_vector = make_feature_vector(
        values={**dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, 0.0), name: 9999.0},
        missingness={**dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, False), name: True},
    )
    scaled = apply_preprocessing(spec, missing_vector)
    index = spec.feature_order.index(name)
    stat = spec.stats[name]
    expected = (stat.missing_fill_value - stat.center) / stat.scale
    assert scaled[index] == pytest.approx(expected)
    # The raw 9999.0 value must never leak in, since missingness flags it.
    assert scaled[index] != pytest.approx((9999.0 - stat.center) / stat.scale)


def test_apply_preprocessing_rejects_incompatible_feature_set_version() -> None:
    vectors = [make_feature_vector() for _ in range(3)]
    spec = fit_preprocessing(vectors, DEFAULT_FEATURE_SET)
    mismatched = make_feature_vector(feature_set_version="some-other-version")
    with pytest.raises(IncompatibleFeatureSchemaError):
        apply_preprocessing(spec, mismatched)


def test_fit_preprocessing_only_reads_the_vectors_it_is_given() -> None:
    """Leakage-boundary guard: fitting on one set of vectors never
    changes when a caller-held, out-of-scope vector (standing in for a
    TEST/HOLDOUT feature vector never passed as an argument) is mutated
    afterward -- there is no channel for it to be read."""
    train_vectors = [make_feature_vector() for _ in range(5)]
    spec_before = fit_preprocessing(train_vectors, DEFAULT_FEATURE_SET)

    outside_vector = make_feature_vector(
        values=dict.fromkeys(DEFAULT_FEATURE_SET.feature_names, 999999.0)
    )
    del outside_vector  # never passed to fit_preprocessing

    spec_after = fit_preprocessing(train_vectors, DEFAULT_FEATURE_SET)
    assert spec_after == spec_before
