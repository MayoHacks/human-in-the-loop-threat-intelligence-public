"""Reads one persisted ``AnalystOutput`` aggregate by ``output_id`` (ADR-0014,
Task 6E) -- read-only, via ``GetAnalystOutput``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_analyst_output --output-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.analyst import GetAnalystOutput
from scripts._shared import add_backend_argument, open_analyst_bundle, print_json_object, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_analyst_bundle(args.backend) as bundle:
            service = GetAnalystOutput(bundle.analyst_outputs)
            output = await service.execute(args.output_id)
            print_json_object(analyst_output=output)

    run(_body)


if __name__ == "__main__":
    main()
