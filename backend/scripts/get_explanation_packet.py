"""Reads one persisted ``ExplanationPacket`` aggregate by ``explanation_id``
(ADR-0013, Task 5A-5) -- read-only, via ``GetExplanationPacket``.

Usage (from ``backend/``, or with ``PYTHONPATH=backend`` set from the repo root)::

    python -m scripts.get_explanation_packet --explanation-id <uuid> \\
        [--backend {memory,postgres}]
"""

import argparse
from uuid import UUID

from app.services.explanation import GetExplanationPacket
from scripts._shared import add_backend_argument, open_phase5a_bundles, print_json_object, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--explanation-id", required=True, type=UUID)
    add_backend_argument(parser)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    async def _body() -> None:
        async with open_phase5a_bundles(args.backend) as bundles:
            service = GetExplanationPacket(bundles.retrieval.explanations)
            packet, feature_contributions, rule_components = await service.execute(
                args.explanation_id
            )
            print_json_object(
                packet=packet,
                feature_contributions=feature_contributions,
                rule_components=rule_components,
            )

    run(_body)


if __name__ == "__main__":
    main()
