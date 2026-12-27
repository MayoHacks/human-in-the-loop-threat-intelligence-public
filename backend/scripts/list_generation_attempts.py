"""Lists every ``GenerationAttempt`` for one ``human_review_packet_id``
(ADR-0014, Task 6E) -- read-only, via ``ListGenerationAttempts``. Includes
failed attempts (queryable for audit/debugging, per ADR-0014 D7), ordered by
``(created_at, attempt_id)`` ascending.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.list_generation_attempts --packet-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.analyst import ListGenerationAttempts
from scripts._shared import add_backend_argument, open_analyst_bundle, print_json, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_analyst_bundle(args.backend) as bundle:
            service = ListGenerationAttempts(bundle.generation_attempts)
            attempts = await service.execute(args.packet_id)
            print_json(attempts)

    run(_body)


if __name__ == "__main__":
    main()
