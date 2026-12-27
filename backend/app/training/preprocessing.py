"""Deterministic feature preprocessing, fit on ``TRAIN`` only (ADR-0012).

Recorded as plain data (``PreprocessingSpec``), not a bundled ``sklearn``
``Pipeline``/``ColumnTransformer`` object -- chosen specifically so the
logistic-regression artifact never needs pickle/joblib/skops for this
step (ADR-0012's model-artifact trust boundary). One shared
``apply_preprocessing`` implementation is used at both training time
(every split) and inference time (single case) -- never two divergent
code paths.

``fit_preprocessing`` must only ever be called with ``TRAIN``-split
feature vectors. This module has no access to any other split -- it
takes exactly the vectors it is given and nothing else, so the leakage
boundary is a property of what a caller passes in, not of anything
enforced internally.
"""

from pydantic import BaseModel, ConfigDict

from app.features.extraction import FeatureVector
from app.features.feature_set import FeatureSetDefinition

_MIN_SCALE = 1.0


class IncompatibleFeatureSchemaError(Exception):
    """Raised when a ``FeatureVector`` does not match a ``PreprocessingSpec``'s
    declared feature set/order."""


class FeatureStat(BaseModel):
    """Fitted, per-feature statistics computed from ``TRAIN`` only.

    ``extra="forbid"``: this type is also used to strictly validate a
    model artifact's embedded ``preprocessing.stats`` entries on load
    (ADR-0012 Task #7) -- an unknown extra key must be rejected, never
    silently ignored."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    center: float
    scale: float
    is_constant: bool
    missing_fill_value: float
    train_min: float
    train_max: float
    train_iqr: float


class PreprocessingSpec(BaseModel):
    """A fitted, versioned, replayable preprocessing transform.

    ``feature_order`` always comes from ``FeatureSetDefinition.feature_names``
    (a ``tuple[str, ...]``), never from ``dict`` iteration order.

    ``extra="forbid"``: this type is also used to strictly validate a
    model artifact's embedded ``preprocessing`` block on load (ADR-0012
    Task #7) -- an unknown extra key must be rejected, never silently
    ignored.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    feature_set_version: str
    feature_order: tuple[str, ...]
    stats: dict[str, FeatureStat]


def _percentile(sorted_values: list[float], fraction: float) -> float:
    """Linear-interpolation percentile over an already-sorted list, the
    same convention used by ``numpy.percentile``'s default ``linear``
    method -- reimplemented locally to avoid depending on ``numpy`` for
    one small, deterministic computation.
    """
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = fraction * (len(sorted_values) - 1)
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(sorted_values) - 1)
    weight = position - lower_index
    lower_value = sorted_values[lower_index]
    upper_value = sorted_values[upper_index]
    return lower_value + weight * (upper_value - lower_value)


def _fit_one_feature(raw_values: list[float]) -> FeatureStat:
    """Fits one feature's statistics from its ``TRAIN``-split raw values.

    ``raw_values`` is expected to already exclude rows this feature was
    flagged missing on, when any non-missing row exists -- see
    ``fit_preprocessing``'s fallback note for the all-missing edge case.
    """
    count = len(raw_values)
    mean = sum(raw_values) / count
    variance = sum((value - mean) ** 2 for value in raw_values) / count
    std = variance**0.5
    is_constant = std == 0.0

    sorted_values = sorted(raw_values)
    q1 = _percentile(sorted_values, 0.25)
    q3 = _percentile(sorted_values, 0.75)

    median = _percentile(sorted_values, 0.5)

    return FeatureStat(
        center=mean,
        scale=_MIN_SCALE if is_constant else std,
        is_constant=is_constant,
        missing_fill_value=median,
        train_min=sorted_values[0],
        train_max=sorted_values[-1],
        train_iqr=q3 - q1,
    )


def fit_preprocessing(
    train_vectors: list[FeatureVector], feature_set: FeatureSetDefinition
) -> PreprocessingSpec:
    """Fits a ``PreprocessingSpec`` from ``train_vectors`` only.

    Raises ``ValueError`` if ``train_vectors`` is empty, or if any vector's
    ``feature_set_version``/``values`` keys do not match ``feature_set``.
    """
    if not train_vectors:
        raise ValueError("fit_preprocessing: train_vectors is empty; nothing to fit")

    expected_names = set(feature_set.feature_names)
    for vector in train_vectors:
        version_mismatch = vector.feature_set_version != feature_set.version
        names_mismatch = set(vector.values) != expected_names
        if version_mismatch or names_mismatch:
            raise IncompatibleFeatureSchemaError(
                f"fit_preprocessing: vector for scenario_id={vector.scenario_id} does not "
                f"match feature_set {feature_set.version!r}"
            )

    stats: dict[str, FeatureStat] = {}
    for name in feature_set.feature_names:
        non_missing = [
            vector.values[name]
            for vector in train_vectors
            if not vector.missingness.get(name, False)
        ]
        # Fallback for the degenerate all-missing case: fit on the raw
        # (default-filled) values rather than raising, so one universally
        # missing feature does not abort fitting every other feature.
        all_values = [vector.values[name] for vector in train_vectors]
        raw_values = non_missing if non_missing else all_values
        stats[name] = _fit_one_feature(raw_values)

    return PreprocessingSpec(
        feature_set_version=feature_set.version,
        feature_order=feature_set.feature_names,
        stats=stats,
    )


def apply_preprocessing(spec: PreprocessingSpec, vector: FeatureVector) -> list[float]:
    """Transforms ``vector`` into an ordered list of scaled floats,
    matching ``spec.feature_order``.

    Raises ``IncompatibleFeatureSchemaError`` if ``vector``'s feature-set
    version or declared feature names do not match ``spec`` exactly --
    this is the structural guard against ever scoring a feature vector
    built under a different feature-set version.
    """
    if vector.feature_set_version != spec.feature_set_version or set(vector.values) != set(
        spec.feature_order
    ):
        raise IncompatibleFeatureSchemaError(
            f"apply_preprocessing: vector for scenario_id={vector.scenario_id} "
            f"(feature_set_version={vector.feature_set_version!r}) does not match "
            f"PreprocessingSpec.feature_set_version={spec.feature_set_version!r}"
        )

    scaled: list[float] = []
    for name in spec.feature_order:
        stat = spec.stats[name]
        is_missing = vector.missingness.get(name, False)
        raw = stat.missing_fill_value if is_missing else vector.values[name]
        scaled.append((raw - stat.center) / stat.scale)
    return scaled
