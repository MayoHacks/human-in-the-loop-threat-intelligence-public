"""Retrieves one model's manifest metadata and current lifecycle status
(ADR-0012 Section T; Task #6).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_model_manifest --model-id <uuid> [--backend {memory,postgres}]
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
            manifest, projection, _history = await service.execute(args.model_id)
            print_json_object(manifest=manifest, lifecycle=projection)

    run(_body)


if __name__ == "__main__":
    main()
