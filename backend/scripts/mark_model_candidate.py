"""Explicit ``EVALUATED -> CANDIDATE`` transition for one model (ADR-0012
Section T; Task #6). Evaluation alone never reaches ``CANDIDATE``
automatically -- this command is the only way.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.mark_model_candidate --model-id <uuid> --actor <str> --rationale <str> \
        [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.training import MarkModelCandidate
from app.services.training_commands import MarkModelCandidateCommand
from scripts._shared import (
    add_actor_and_rationale_arguments,
    add_backend_argument,
    build_clock,
    open_phase5a_bundles,
    print_json,
    run,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-id", required=True, type=UUID)
    add_actor_and_rationale_arguments(parser)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = MarkModelCandidate(
                bundles.training.model_manifests, bundles.main.audit, build_clock()
            )
            projection = await service.execute(
                MarkModelCandidateCommand(
                    model_id=args.model_id, actor=args.actor, rationale=args.rationale
                )
            )
            print_json(projection)

    run(_body)


if __name__ == "__main__":
    main()
