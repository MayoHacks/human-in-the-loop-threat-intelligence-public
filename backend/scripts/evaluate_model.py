"""Evaluates one registered, previously trained model against its own
dataset snapshot's TEST split, reloading its durable artifact through
``TrustedArtifactLoader`` (ADR-0012 Section T; Task #7).

For ``--backend postgres``, the training and evaluation repositories are
built against ONE shared database session (never two independent sibling
unit-of-work sessions) -- ``EvaluateTrainedModel`` inserts a
``benchmark_runs`` row and, in the same logical operation, updates
``model_manifests.evaluation_linkage`` (a real foreign key into
``benchmark_runs``) via ``record_evaluation``; two separate sessions
cannot satisfy that FK check until one of them commits (see
``app.services.training.EvaluateTrainedModel``'s own docstring).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.evaluate_model --model-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from app.adapters.filesystem_artifact_store import build_filesystem_artifact_store
from app.adapters.memory_evaluation import build_in_memory_evaluation_repository_bundle
from app.adapters.memory_training import build_in_memory_training_repository_bundle
from app.adapters.postgres.evaluation_repositories import (
    PostgresBenchmarkRunRepository,
    PostgresDatasetManifestRepository,
    PostgresMetricResultRepository,
    PostgresPredictionRepository,
)
from app.adapters.postgres.evaluation_unit_of_work import EvaluationPostgresRepositoryBundle
from app.adapters.postgres.training_repositories import (
    PostgresCalibrationResultRepository,
    PostgresHyperparameterTrialRepository,
    PostgresModelArtifactRepository,
    PostgresModelLifecycleEventRepository,
    PostgresModelManifestRepository,
    PostgresTrainingRunRepository,
)
from app.adapters.postgres.training_unit_of_work import TrainingPostgresRepositoryBundle
from app.config import get_artifact_root, get_database_url
from app.db.engine import build_async_engine, build_session_factory
from app.repositories.evaluation_bundle import EvaluationRepositoryBundle
from app.repositories.training_bundle import TrainingRepositoryBundle
from app.services.artifact_loader import TrustedArtifactLoader
from app.services.training import EvaluateTrainedModel
from app.services.training_commands import EvaluateTrainedModelCommand
from scripts._shared import add_backend_argument, build_clock, print_json_object, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


@asynccontextmanager
async def _open_shared_bundles(
    backend: str,
) -> AsyncIterator[tuple[TrainingRepositoryBundle, EvaluationRepositoryBundle]]:
    """Opens the training and evaluation bundles ``EvaluateTrainedModel``
    needs, sharing one database session/transaction for ``"postgres"`` --
    see this module's own docstring for why that sharing is required. For
    ``"memory"``, this is simply the same two in-memory bundle instances
    for the lifetime of this one command (no real transaction to share)."""
    if backend == "postgres":
        engine = build_async_engine(get_database_url())
        try:
            session_factory = build_session_factory(engine)
            session = session_factory()
            await session.begin()
            try:
                training_bundle = TrainingPostgresRepositoryBundle(
                    training_runs=PostgresTrainingRunRepository(session),
                    hyperparameter_trials=PostgresHyperparameterTrialRepository(session),
                    calibration_results=PostgresCalibrationResultRepository(session),
                    model_manifests=PostgresModelManifestRepository(session),
                    model_lifecycle_events=PostgresModelLifecycleEventRepository(session),
                    model_artifacts=PostgresModelArtifactRepository(session),
                )
                evaluation_bundle = EvaluationPostgresRepositoryBundle(
                    dataset_manifests=PostgresDatasetManifestRepository(session),
                    benchmark_runs=PostgresBenchmarkRunRepository(session),
                    metric_results=PostgresMetricResultRepository(session),
                    predictions=PostgresPredictionRepository(session),
                )
                yield training_bundle, evaluation_bundle
            except BaseException:
                await session.rollback()
                raise
            else:
                await session.commit()
            finally:
                await session.close()
        finally:
            await engine.dispose()
    else:
        yield (
            build_in_memory_training_repository_bundle(),
            build_in_memory_evaluation_repository_bundle(),
        )


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        artifact_store = build_filesystem_artifact_store(get_artifact_root())

        async with _open_shared_bundles(args.backend) as (training_bundle, eval_bundle):
            loader = TrustedArtifactLoader(
                training_bundle.model_manifests,
                training_bundle.model_artifacts,
                training_bundle.training_runs,
                artifact_store,
            )
            loaded = await loader.load(args.model_id)

            service = EvaluateTrainedModel(
                training_bundle.model_manifests,
                eval_bundle.dataset_manifests,
                eval_bundle.benchmark_runs,
                eval_bundle.metric_results,
                eval_bundle.predictions,
                loaded.predictor,
                build_clock(),
            )
            result = await service.execute(EvaluateTrainedModelCommand(model_id=args.model_id))
            print_json_object(
                model_id=str(args.model_id),
                dataset_id=str(result.dataset_id),
                status=result.status,
                predictor_name=result.predictor_name,
                predictor_version=result.predictor_version,
            )

    run(_body)


if __name__ == "__main__":
    main()
