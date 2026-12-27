"""Retrieves one training run's metadata (ADR-0012 Section T; Task #6).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_training_run --training-run-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.training import GetTrainingRun
from scripts._shared import add_backend_argument, open_training_bundle, print_json, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-run-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_training_bundle(args.backend) as bundle:
            service = GetTrainingRun(bundle.training_runs)
            result = await service.execute(args.training_run_id)
            print_json(result)

    run(_body)


if __name__ == "__main__":
    main()
