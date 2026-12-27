"""Deterministic, canonical plain-JSON serialization *and* strict schema
validation of a trusted logistic-regression model artifact (ADR-0012
Section L; Task #5 artifact boundary; Task #7 trusted-loader boundary).

This module only builds, serializes, parses, and structurally validates
the payload *bytes* -- it never writes or reads them from any store.
Durable persistence (``app.adapters.filesystem_artifact_store
.FilesystemArtifactStore``) and trusted, checksum/manifest-verified loading
(``app.services.artifact_loader.TrustedArtifactLoader``) are separate,
I/O-owning layers built on top of the pure functions here.

Uses stdlib ``json`` only -- never pickle, never joblib, never cloudpickle,
never anything that could reconstruct an arbitrary Python object on load.
Every value in an artifact is a plain number, string, list, or mapping;
``ArtifactPayload`` below is the single allowlisted schema every field must
match, with ``extra="forbid"`` at every level (including the shared
``PreprocessingSpec``/``AbstentionConfig`` domain types, which also declare
``extra="forbid"`` for this exact reason) -- an unknown key anywhere in the
artifact is rejected before it is ever used to build a predictor. There is
no dynamic class lookup anywhere in this module: every field is validated
against a fixed, statically declared type, never a class named inside the
artifact itself.
"""

import json
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.evaluation.metrics import CalibrationBin
from app.training.calibration import SigmoidCalibrationParams
from app.training.contract import AbstentionConfig, AlgorithmId
from app.training.preprocessing import PreprocessingSpec

ARTIFACT_FORMAT = "logreg_json_v1"
"""Coarse-grained, DB-recorded serialization-format identifier
(``model_artifacts.format`` / ``model_manifests.artifact_format``) --
distinct from, and unrelated to, ``ARTIFACT_SCHEMA_NAME``/
``ARTIFACT_SCHEMA_VERSION`` below, which describe the payload's own
self-description embedded in the JSON bytes themselves."""

ARTIFACT_SCHEMA_NAME: Literal["logistic-regression-predictor"] = "logistic-regression-predictor"
ARTIFACT_SCHEMA_VERSION: Literal["1.0"] = "1.0"

MAX_ARTIFACT_SIZE_BYTES = 5 * 1024 * 1024
"""Approved maximum artifact size, enforced by the loader before any byte
is read into memory for parsing (ADR-0012 Task #7) -- generous headroom
over a real logistic-regression artifact's actual size (a few KB for this
project's bounded feature sets), bounding a pathological or tampered file."""

_ALLOWED_DEPENDENCY_METADATA_KEYS = frozenset({"python", "numpy", "scikit_learn"})


class ArtifactSerializationError(Exception):
    """Raised when a payload cannot be serialized to canonical JSON -- e.g.
    a NaN/Infinity float in a fitted parameter, which
    ``serialize_artifact_payload`` rejects outright (``json.dumps(...,
    allow_nan=False)``) rather than silently emitting the non-standard
    ``NaN``/``Infinity`` tokens Python's ``json`` module would otherwise
    produce."""


class ArtifactDecodeError(Exception):
    """Raised when raw artifact bytes are not valid UTF-8, not valid JSON,
    or contain a non-finite numeric token (``NaN``/``Infinity``/
    ``-Infinity``) -- rejected before any schema validation is attempted."""


class ArtifactSchemaValidationError(Exception):
    """Raised when decoded artifact JSON does not match ``ArtifactPayload``
    exactly -- an unknown field, a missing required field, or a
    wrong-shaped value anywhere in the payload."""


class ArtifactModelParameters(BaseModel):
    """The fitted logistic-regression coefficients and intercept -- plain
    numbers only, never a serialized estimator object."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    coefficients: list[float]
    intercept: float


class ArtifactCalibration(BaseModel):
    """Sigmoid (Platt) calibration parameters -- the only calibration
    method this project implements (ADR-0012)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    method: Literal["sigmoid"]
    a: float
    b: float


class ArtifactThresholdPolicy(BaseModel):
    """The decision threshold and the objective it was selected under."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold: float = Field(ge=0.0, le=1.0)
    objective: str


class ArtifactPayload(BaseModel):
    """The full, strictly allowlisted shape of a trusted model artifact.

    Every field is required and every level forbids unknown extra keys
    (directly here, and on the reused ``PreprocessingSpec``/
    ``AbstentionConfig``/``CalibrationBin`` domain types, which declare
    ``extra="forbid"`` for this exact reason) -- an artifact with an extra,
    missing, or wrong-shaped field is rejected by ``pydantic.ValidationError``
    before ``TrustedArtifactLoader`` ever cross-checks it against a database
    manifest or builds a predictor from it.

    ``calibration``/``calibration_bins`` are both ``None`` together (the
    no-calibration fallback -- the approved, documented empty
    representation) or both present together (sigmoid calibration passed
    its minimum-support gate); a payload with exactly one of the two set is
    rejected by ``_check_calibration_consistency`` below. When present,
    ``calibration_bins`` is the model's fitted, post-calibration bins
    (``app.training.calibration.CalibrationReport.calibration_bins_after``)
    -- the exact same values ``evaluate_abstention``'s
    ``CALIBRATION_BIN_SUPPORT`` check reads at training time -- verified to
    be contiguous, sorted, and cover exactly ``[0, 1]`` with no gap or
    overlap (deterministic bin ordering).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    artifact_schema: Literal["logistic-regression-predictor"]
    artifact_schema_version: Literal["1.0"]
    algorithm_id: Literal["logistic_regression"]
    model_id: UUID
    model_version: str = Field(min_length=1)
    training_run_id: UUID
    feature_set_version: str = Field(min_length=1)
    label_definition_version: str = Field(min_length=1)
    ordered_feature_schema: list[str] = Field(min_length=1)
    dependency_metadata: dict[str, str]
    model_parameters: ArtifactModelParameters
    preprocessing: PreprocessingSpec
    calibration: ArtifactCalibration | None
    calibration_bins: list[CalibrationBin] | None
    threshold_policy: ArtifactThresholdPolicy
    abstention_policy: AbstentionConfig

    @model_validator(mode="after")
    def _check_calibration_consistency(self) -> Self:
        if (self.calibration is None) != (self.calibration_bins is None):
            raise ValueError(
                "calibration and calibration_bins must either both be null (the "
                "no-calibration fallback) or both be present (sigmoid calibration) -- "
                f"got calibration={self.calibration!r}, "
                f"calibration_bins={'<present>' if self.calibration_bins is not None else None!r}"
            )
        if self.calibration_bins is not None:
            bins = self.calibration_bins
            if not bins:
                raise ValueError("calibration_bins must not be an empty list when present")
            if bins[0].bin_lower != 0.0:
                raise ValueError(
                    f"calibration_bins must start at bin_lower=0.0, got {bins[0].bin_lower}"
                )
            if bins[-1].bin_upper != 1.0:
                raise ValueError(
                    f"calibration_bins must end at bin_upper=1.0, got {bins[-1].bin_upper}"
                )
            for previous, current in zip(bins, bins[1:], strict=False):
                if current.bin_lower != previous.bin_upper:
                    raise ValueError(
                        "calibration_bins must be contiguous and sorted with no gap or "
                        f"overlap: bin ending at {previous.bin_upper} is followed by one "
                        f"starting at {current.bin_lower}"
                    )
        return self


def build_dependency_metadata(*, python: str, numpy: str, scikit_learn: str) -> dict[str, str]:
    """Builds the artifact's allowlisted ``dependency_metadata`` block --
    exactly ``{"python", "numpy", "scikit_learn"}``, never the broader,
    audit-oriented dependency set ``app.services.training`` separately
    records on ``TrainingRunRecord.environment``."""
    return {"python": python, "numpy": numpy, "scikit_learn": scikit_learn}


def build_artifact_payload(
    *,
    model_id: UUID,
    training_run_id: UUID,
    algorithm_id: AlgorithmId,
    model_version: str,
    feature_set_version: str,
    label_definition_version: str,
    preprocessing: PreprocessingSpec,
    coef: tuple[float, ...],
    intercept: float,
    calibration: SigmoidCalibrationParams | None,
    calibration_bins: list[CalibrationBin] | None,
    threshold: float,
    threshold_objective: str,
    abstention_config: AbstentionConfig,
    dependency_metadata: dict[str, str],
) -> dict[str, Any]:
    """Assembles the plain-JSON-safe, self-describing artifact payload dict
    (ADR-0012 Task #7).

    Every field is already a plain, JSON-safe type (``model_dump(mode=
    "json")`` on the nested Pydantic types, plain ``list``/``float``/``str``
    everywhere else) -- ``serialize_artifact_payload`` performs no further
    type coercion of its own, only formatting. ``dependency_metadata`` must
    already be restricted to exactly ``{"python", "numpy", "scikit_learn"}``
    (see ``build_dependency_metadata``) -- this function does not itself
    filter or validate the caller-supplied mapping.

    ``calibration_bins`` must be ``None`` exactly when ``calibration`` is
    ``None`` (the no-calibration fallback) -- i.e. the model's fitted,
    post-calibration bins
    (``app.training.calibration.CalibrationReport.calibration_bins_after``),
    passed straight through, never recomputed here. This function does not
    itself enforce that consistency; ``ArtifactPayload``'s own validator
    does, on every build (via ``validate_artifact_schema``, if the caller
    round-trips through it) and on every load.
    """
    return {
        "artifact_schema": ARTIFACT_SCHEMA_NAME,
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "algorithm_id": algorithm_id.value,
        "model_id": str(model_id),
        "model_version": model_version,
        "training_run_id": str(training_run_id),
        "feature_set_version": feature_set_version,
        "label_definition_version": label_definition_version,
        "ordered_feature_schema": list(preprocessing.feature_order),
        "dependency_metadata": dict(dependency_metadata),
        "model_parameters": {"coefficients": list(coef), "intercept": intercept},
        "preprocessing": preprocessing.model_dump(mode="json"),
        "calibration": (
            {"method": "sigmoid", "a": calibration.a, "b": calibration.b}
            if calibration is not None
            else None
        ),
        "calibration_bins": (
            [calibration_bin.model_dump(mode="json") for calibration_bin in calibration_bins]
            if calibration_bins is not None
            else None
        ),
        "threshold_policy": {"threshold": threshold, "objective": threshold_objective},
        "abstention_policy": abstention_config.model_dump(mode="json"),
    }


def serialize_artifact_payload(payload: dict[str, Any]) -> bytes:
    """Canonical, deterministic serialization: sorted keys, stable
    separators, UTF-8-encoded bytes. Two calls with an equal ``payload``
    always produce byte-identical output. The single implementation shared
    by artifact creation, checksum calculation, tests, and reproducibility
    checks -- no other module in this codebase serializes an artifact
    payload independently.

    Raises ``ArtifactSerializationError`` if ``payload`` contains a
    NaN/Infinity float -- rejected outright rather than silently emitted.
    """
    try:
        text = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
            ensure_ascii=False,
        )
    except ValueError as exc:
        raise ArtifactSerializationError(
            f"artifact payload could not be serialized to canonical JSON: {exc}"
        ) from exc
    return text.encode("utf-8")


def _reject_non_finite_constant(token: str) -> float:
    raise ArtifactDecodeError(
        f"artifact JSON contains a non-finite numeric token {token!r}; "
        "NaN/Infinity/-Infinity are never valid artifact values"
    )


def decode_and_parse_canonical_json(raw: bytes) -> dict[str, Any]:
    """Strictly decodes ``raw`` as UTF-8 and parses it as JSON, rejecting
    the non-standard ``NaN``/``Infinity``/``-Infinity`` tokens Python's
    ``json`` module otherwise accepts on load even though
    ``serialize_artifact_payload`` (``allow_nan=False``) never emits them --
    a tampered or hand-crafted artifact must not slip a non-finite value
    past parsing.

    Raises ``ArtifactDecodeError`` for invalid UTF-8, malformed JSON, a
    non-finite numeric token, or a top-level JSON value that is not an
    object.
    """
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ArtifactDecodeError(f"artifact bytes are not valid UTF-8: {exc}") from exc

    try:
        payload = json.loads(text, parse_constant=_reject_non_finite_constant)
    except ArtifactDecodeError:
        raise
    except ValueError as exc:
        raise ArtifactDecodeError(f"artifact bytes are not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ArtifactDecodeError(
            f"artifact JSON top-level value must be an object, got {type(payload).__name__}"
        )
    return payload


def validate_artifact_schema(payload: dict[str, Any]) -> ArtifactPayload:
    """Validates decoded artifact JSON against the single allowlisted
    ``ArtifactPayload`` schema.

    Raises ``ArtifactSchemaValidationError`` (never a bare
    ``pydantic.ValidationError``) for any unknown field, missing required
    field, or wrong-shaped value -- at any level, including nested
    ``preprocessing``/``abstention_policy`` blocks.
    """
    try:
        return ArtifactPayload.model_validate(payload)
    except ValidationError as exc:
        raise ArtifactSchemaValidationError(
            f"artifact JSON does not match the allowlisted artifact schema: {exc}"
        ) from exc
