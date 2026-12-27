"""Trusted, checksum/manifest-verified model-artifact loading (ADR-0012
Task #7).

``TrustedArtifactLoader`` is the *only* way a persisted artifact is ever
turned back into a ``Predictor``. It takes only a ``model_id`` -- never a
caller-supplied path -- and resolves everything else (the registered
artifact's relative path, the expected checksum, the expected feature
order, the expected dependency metadata) from the training repositories
before ever reading a byte through the injected ``ArtifactStore``.

**No status gating happens here.** This loader answers exactly one
question: does a registered, checksum-verified, schema-valid,
manifest-consistent artifact exist for this ``model_id``, and if so,
reconstruct exactly the ``Predictor`` that was trained. Callers decide
what lifecycle status is acceptable for their own purpose --
``RunTrustedModelInference`` requires
``APPROVED_FOR_SYNTHETIC_EVALUATION``; a future ``evaluate_model.py`` CLI
flow only needs ``TRAINED``/``CANDIDATE`` (``EvaluateTrainedModel``'s own
existing precondition). Mixing that decision into this loader would mean
two different, potentially inconsistent status checks living in two
places instead of one.

**Required verification sequence**, per ADR-0012 Task #7:

1. Load the model manifest and registered artifact metadata (``RecordNotFoundError``
   if either is missing).
2. Read the exact artifact bytes through the injected ``ArtifactStore``
   (which itself enforces path confinement and a maximum size before ever
   returning bytes).
3. Compute and compare the SHA-256 checksum against the registered value
   *before* any JSON parsing (``ArtifactChecksumMismatchError``).
4. Strictly decode UTF-8 and parse JSON, rejecting NaN/Infinity
   (``app.training.artifact.ArtifactDecodeError``).
5. Validate against the single allowlisted ``ArtifactPayload`` schema,
   rejecting any unknown/missing/wrong-shaped field
   (``app.training.artifact.ArtifactSchemaValidationError``).
6. Cross-check the artifact's self-described identity/contract/dependency
   fields against the registered ``ModelManifestRecord``/
   ``TrainingRunRecord`` (``ArtifactManifestMismatchError``), including
   whether calibration/calibration-bin data is present at all -- required
   exactly when ``manifest.calibration_method == "sigmoid"``, forbidden
   otherwise.
7. Validate coefficient/feature-schema dimensions agree.
8. Reconstruct a ``TrainedModelPredictorAdapter`` from the now-fully-verified
   primitive values -- including ``calibration_bins`` (the model's fitted,
   post-calibration bins, embedded verbatim in the artifact and never
   recomputed here) -- never by dynamically importing or instantiating a
   class named inside the artifact.

No loaded predictor is cached across calls in this task -- a fresh,
fully-verified load happens on every call, per ADR-0012 Task #7's
"prefer a fresh verified load initially" guidance.
"""

from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from app.features.registry import resolve_feature_set
from app.repositories.artifact_store import ArtifactStore
from app.repositories.training_interfaces import (
    ModelArtifactRepository,
    ModelManifestRepository,
    TrainingRunRepository,
)
from app.repositories.training_records import ModelLifecycleProjection, ModelManifestRecord
from app.services.training_errors import (
    ArtifactChecksumMismatchError,
    ArtifactManifestMismatchError,
)
from app.training.artifact import (
    build_dependency_metadata,
    decode_and_parse_canonical_json,
    validate_artifact_schema,
)
from app.training.calibration import SigmoidCalibrationParams
from app.training.predictor_adapter import (
    TrainedLogisticRegressionModel,
    TrainedModelPredictorAdapter,
)


@dataclass(frozen=True)
class LoadedTrainedModel:
    """A fully verified, freshly reconstructed trained predictor, together
    with the manifest/projection ``TrustedArtifactLoader`` already had to
    load to verify it -- so a caller never needs a second repository round
    trip just to check lifecycle status."""

    predictor: TrainedModelPredictorAdapter
    manifest: ModelManifestRecord
    projection: ModelLifecycleProjection


def _mismatch(field: str, expected: object, actual: object) -> ArtifactManifestMismatchError:
    return ArtifactManifestMismatchError(
        f"artifact field {field!r} does not match the registered manifest: "
        f"expected {expected!r}, artifact declared {actual!r}"
    )


class TrustedArtifactLoader:
    """Loads and verifies one model's artifact by ``model_id``. See the
    module docstring for the full verification sequence."""

    def __init__(
        self,
        model_manifests: ModelManifestRepository,
        model_artifacts: ModelArtifactRepository,
        training_runs: TrainingRunRepository,
        artifact_store: ArtifactStore,
    ) -> None:
        self._model_manifests = model_manifests
        self._model_artifacts = model_artifacts
        self._training_runs = training_runs
        self._artifact_store = artifact_store

    async def load(self, model_id: UUID) -> LoadedTrainedModel:
        manifest = await self._model_manifests.get(model_id)
        projection = await self._model_manifests.get_lifecycle_projection(model_id)
        artifact_record = await self._model_artifacts.get_for_model(model_id)
        training_run = await self._training_runs.get(manifest.training_run_id)

        raw = await self._artifact_store.read(artifact_record.relative_path)

        actual_checksum = sha256(raw).hexdigest()
        if actual_checksum != artifact_record.checksum:
            raise ArtifactChecksumMismatchError(
                f"artifact checksum mismatch for model_id={model_id}: registered "
                f"checksum={artifact_record.checksum!r}, recomputed={actual_checksum!r}; "
                "the artifact file was tampered with or corrupted"
            )

        decoded = decode_and_parse_canonical_json(raw)
        payload = validate_artifact_schema(decoded)

        if payload.algorithm_id != manifest.algorithm_id:
            raise _mismatch("algorithm_id", manifest.algorithm_id, payload.algorithm_id)
        if payload.model_id != manifest.model_id:
            raise _mismatch("model_id", manifest.model_id, payload.model_id)
        if payload.model_version != manifest.algorithm_version:
            raise _mismatch("model_version", manifest.algorithm_version, payload.model_version)
        if payload.training_run_id != manifest.training_run_id:
            raise _mismatch(
                "training_run_id", manifest.training_run_id, payload.training_run_id
            )
        if payload.feature_set_version != manifest.feature_set_version:
            raise _mismatch(
                "feature_set_version", manifest.feature_set_version, payload.feature_set_version
            )
        if payload.label_definition_version != manifest.label_definition_version:
            raise _mismatch(
                "label_definition_version",
                manifest.label_definition_version,
                payload.label_definition_version,
            )

        expected_feature_order = list(
            resolve_feature_set(manifest.feature_set_version).feature_names
        )
        if payload.ordered_feature_schema != expected_feature_order:
            raise _mismatch(
                "ordered_feature_schema", expected_feature_order, payload.ordered_feature_schema
            )
        if list(payload.preprocessing.feature_order) != payload.ordered_feature_schema:
            raise _mismatch(
                "preprocessing.feature_order",
                payload.ordered_feature_schema,
                list(payload.preprocessing.feature_order),
            )

        expected_dependency_metadata = build_dependency_metadata(
            python=training_run.environment.get("python_version", ""),
            numpy=training_run.environment.get("numpy", ""),
            scikit_learn=training_run.environment.get("scikit-learn", ""),
        )
        if payload.dependency_metadata != expected_dependency_metadata:
            raise _mismatch(
                "dependency_metadata", expected_dependency_metadata, payload.dependency_metadata
            )

        if payload.threshold_policy.threshold != manifest.threshold:
            raise _mismatch(
                "threshold_policy.threshold", manifest.threshold, payload.threshold_policy.threshold
            )
        if payload.threshold_policy.objective != manifest.threshold_objective:
            raise _mismatch(
                "threshold_policy.objective",
                manifest.threshold_objective,
                payload.threshold_policy.objective,
            )
        if payload.abstention_policy.model_dump(mode="json") != manifest.abstention_config:
            raise _mismatch(
                "abstention_policy",
                manifest.abstention_config,
                payload.abstention_policy.model_dump(mode="json"),
            )

        expected_has_calibration = manifest.calibration_method == "sigmoid"
        actual_has_calibration = payload.calibration is not None
        if expected_has_calibration != actual_has_calibration:
            raise _mismatch(
                "calibration/calibration_bins presence",
                manifest.calibration_method,
                "present" if actual_has_calibration else None,
            )

        if len(payload.model_parameters.coefficients) != len(payload.ordered_feature_schema):
            raise ArtifactManifestMismatchError(
                f"artifact for model_id={model_id} declares "
                f"{len(payload.model_parameters.coefficients)} coefficient(s) but "
                f"{len(payload.ordered_feature_schema)} feature(s) in its ordered feature "
                "schema; these must match exactly"
            )

        calibration = None
        if payload.calibration is not None:
            calibration = SigmoidCalibrationParams(a=payload.calibration.a, b=payload.calibration.b)

        # payload.calibration_bins is None exactly when payload.calibration is
        # None (ArtifactPayload's own validator enforces this) -- reconstructed
        # verbatim from the validated artifact, never recomputed here.
        calibration_bins = (
            list(payload.calibration_bins) if payload.calibration_bins is not None else None
        )

        model = TrainedLogisticRegressionModel(
            coef=tuple(payload.model_parameters.coefficients),
            intercept=payload.model_parameters.intercept,
            preprocessing=payload.preprocessing,
            calibration=calibration,
            calibration_bins=calibration_bins,
            threshold=payload.threshold_policy.threshold,
            abstention_config=payload.abstention_policy,
            algorithm_version=payload.model_version,
            decision_policy_version=manifest.decision_policy_version,
        )
        predictor = TrainedModelPredictorAdapter(model)
        return LoadedTrainedModel(predictor=predictor, manifest=manifest, projection=projection)
