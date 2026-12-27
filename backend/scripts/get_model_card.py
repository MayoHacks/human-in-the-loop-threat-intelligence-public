"""Retrieves one approved-or-candidate model's card: the fixed narrative
fields recorded at training time, plus enough identity/version context to
read on its own (ADR-0012 Section T; Task #6).

This is the already-persisted ``ModelManifestRecord.model_card`` (written
once at training time), not a freshly computed report -- ADR-0012 Section
O's fuller model-card vision (dataset/metrics/comparison narrative) is a
later task's responsibility, not implemented here.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_model_card --model-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.training import GetModelManifest
from scripts._shared import add_backend_argument, open_training_bundle, print_json_object, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_training_bundle(args.backend) as bundle:
            service = GetModelManifest(bundle.model_manifests, bundle.model_lifecycle_events)
            manifest, _projection, _history = await service.execute(args.model_id)
            print_json_object(
                model_id=str(manifest.model_id),
                algorithm_id=manifest.algorithm_id,
                algorithm_version=manifest.algorithm_version,
                decision_policy_version=manifest.decision_policy_version,
                feature_set_version=manifest.feature_set_version,
                label_definition_version=manifest.label_definition_version,
                calibration_method=manifest.calibration_method,
                threshold=manifest.threshold,
                model_card=manifest.model_card,
                disclosure=manifest.disclosure,
            )

    run(_body)


if __name__ == "__main__":
    main()
