"""Trains one logistic-regression model from an existing, registered
dataset snapshot and persists it durably (ADR-0012 Section T; Task #7).

Writes the model artifact through ``FilesystemArtifactStore`` (never the
in-memory, test/development-only adapter) rooted at
``app.config.get_artifact_root()`` -- this is the durable CLI training
path Task #6 deferred pending that adapter.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.train_model --dataset-id <uuid> --algorithm-id logistic_regression \\
        --config-version <str> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.config import get_artifact_root
from app.services.training import StartTrainingRun
from app.services.training_commands import StartTrainingRunCommand
from app.training.contract import AlgorithmId
from app.training.hyperparameters import UnsupportedAlgorithmError
from app.training.registry import resolve_training_config
from scripts._shared import (
    add_backend_argument,
    build_clock,
    open_evaluation_bundle,
    open_training_bundle,
    print_json_object,
    run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-id", required=True, type=UUID)
    parser.add_argument(
        "--algorithm-id",
        required=True,
        choices=[member.value for member in AlgorithmId],
        help="Must match the registered training-config-version's own algorithm_id.",
    )
    parser.add_argument(
        "--config-version",
        required=True,
        help="A registered app.training.registry training-config version identifier.",
    )
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        training_config = resolve_training_config(args.config_version)
        if training_config.algorithm_id.value != args.algorithm_id:
            raise UnsupportedAlgorithmError(
                f"--algorithm-id {args.algorithm_id!r} does not match "
                f"--config-version {args.config_version!r}'s registered algorithm_id "
                f"{training_config.algorithm_id.value!r}"
            )

        artifact_store = build_filesystem_artifact_store(get_artifact_root())
        async with (
            open_evaluation_bundle(args.backend) as eval_bundle,
            open_training_bundle(args.backend) as training_bundle,
        ):
            service = StartTrainingRun(
                eval_bundle.dataset_manifests,
                training_bundle.training_runs,
                training_bundle.hyperparameter_trials,
                training_bundle.calibration_results,
                training_bundle.model_manifests,
                training_bundle.model_artifacts,
                artifact_store,
                build_clock(),
            )
            result = await service.execute(
                StartTrainingRunCommand(
                    dataset_id=args.dataset_id, training_config_version=args.config_version
                )
            )
            print_json_object(
                training_run_id=str(result.training_run.training_run_id),
                model_id=str(result.model_manifest.model_id),
                algorithm_id=result.model_manifest.algorithm_id,
                algorithm_version=result.model_manifest.algorithm_version,
                artifact_checksum=result.model_artifact.checksum,
                artifact_size_bytes=result.model_artifact.size_bytes,
            )

    run(_body)


if __name__ == "__main__":
    main()
