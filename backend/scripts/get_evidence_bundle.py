"""Reads one persisted ``EvidenceBundle`` by ``bundle_id`` (ADR-0013, Task
5A-5) -- read-only, via ``GetEvidenceBundle``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_evidence_bundle --bundle-id <uuid> [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.retrieval import GetEvidenceBundle
from scripts._shared import add_backend_argument, open_phase5a_bundles, print_json, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = GetEvidenceBundle(bundles.retrieval.evidence_bundles)
            bundle = await service.execute(args.bundle_id)
            print_json(bundle)

    run(_body)


if __name__ == "__main__":
    main()
