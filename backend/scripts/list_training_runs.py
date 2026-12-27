"""Lists every stored training run's metadata (ADR-0012 Section T; Task #6).

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.list_training_runs [--backend {memory,postgres}]
"""

import argparse

from app.services.training import ListTrainingRuns
from scripts._shared import add_backend_argument, open_training_bundle, print_json, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_training_bundle(args.backend) as bundle:
            service = ListTrainingRuns(bundle.training_runs)
            result = await service.execute()
            print_json(result)

    run(_body)


if __name__ == "__main__":
    main()
