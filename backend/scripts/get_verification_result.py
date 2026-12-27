"""Reads one persisted ``VerificationResult`` aggregate by ``verification_id``
(ADR-0014, Task 6E) -- read-only, via ``GetVerificationResult``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_verification_result --verification-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.analyst import GetVerificationResult
from scripts._shared import add_backend_argument, open_analyst_bundle, print_json_object, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verification-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_analyst_bundle(args.backend) as bundle:
            service = GetVerificationResult(bundle.verification_results)
            verification_result = await service.execute(args.verification_id)
            print_json_object(verification_result=verification_result)

    run(_body)


if __name__ == "__main__":
    main()
