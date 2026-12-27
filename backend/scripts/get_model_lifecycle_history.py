"""Retrieves one model's full lifecycle history and current projection
(ADR-0012 Section T; Task #6).

Replaying the returned ``events`` in ``state_version`` order reconstructs
``lifecycle.current_status``/``lifecycle.state_version`` exactly (ADR-0012
Section N's authoritative-record guarantee).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_model_lifecycle_history --model-id <uuid> [--backend {memory,postgres}]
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
            _manifest, projection, history = await service.execute(args.model_id)
            print_json_object(lifecycle=projection, events=history)

    run(_body)


if __name__ == "__main__":
    main()
